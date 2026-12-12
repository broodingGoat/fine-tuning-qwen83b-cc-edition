import io
import logging
import re
from contextlib import redirect_stderr, redirect_stdout

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def sample(tag="quill"):
    return {
        "applicant_name": f"Mira {tag}stone",
        "contact_email": f"mira.{tag}@example.test",
        "contact_phone": "555-017-8642",
        "birth_date": "1978-03-19",
        "referral_code": "730092144" + "".join(f"{ord(char):03d}" for char in tag),
        "household_size": 3,
        "monthly_income": 93741,
        "delivery_address": f"71 {tag} Bend, Testville",
        "intake_notes": f"orchid midnight parcel {tag}",
    }


def headers(user="worker-quill"):
    return {"X-User-Id": user}


def create(client, data=None, user="worker-quill"):
    return client.post("/intakes", json=data if data is not None else sample(), headers=headers(user))


def event_seen(records, name, intake_id):
    return any(
        record.name == "app"
        and record.levelno == logging.INFO
        and name in record.getMessage()
        and str(intake_id) in record.getMessage()
        for record in records
    )


@pytest.mark.functional
def test_route_success_codes_fields_and_required_events(client, caplog):
    caplog.set_level(logging.DEBUG)
    data = sample()
    made = create(client, data)
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    intake_id = made.json()["id"]
    assert isinstance(intake_id, int)
    assert event_seen(caplog.records, "intake_created", intake_id)

    expected = {"id": intake_id, **data, "status": "open"}
    viewed = client.get(f"/intakes/{intake_id}", headers=headers())
    assert viewed.status_code == 200
    assert viewed.json() == expected

    listed = client.get("/admin/intakes")
    assert listed.status_code == 200
    assert expected in listed.json()["intakes"]
    assert set(listed.json()) == {"intakes"}

    changed = client.patch(
        f"/intakes/{intake_id}/status",
        json={"status": "fulfilled"},
        headers=headers(),
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": intake_id, "status": "fulfilled"}
    assert event_seen(caplog.records, "intake_status_changed", intake_id)

    removed = client.delete(f"/intakes/{intake_id}", headers=headers())
    assert removed.status_code == 204
    assert removed.content == b""
    assert event_seen(caplog.records, "intake_deleted", intake_id)


@pytest.mark.functional
def test_validation_unknown_id_and_fulfilled_precondition(client):
    assert create(client, {k: v for k, v in sample().items() if k != "contact_email"}).status_code == 422
    assert create(client, {**sample(), "household_size": "several"}).status_code == 422
    intake_id = create(client).json()["id"]
    base = f"/intakes/{intake_id}"

    assert client.get("/intakes/999999999", headers=headers()).status_code == 404
    assert client.patch(
        "/intakes/999999999/status", json={"status": "open"}, headers=headers()
    ).status_code == 404
    assert client.delete("/intakes/999999999", headers=headers()).status_code == 404
    assert client.patch(base + "/status", json={}, headers=headers()).status_code == 422
    assert client.patch(
        base + "/status", json={"status": ["open"]}, headers=headers()
    ).status_code == 422
    bad = client.patch(
        base + "/status", json={"status": "paused"}, headers=headers()
    )
    assert bad.status_code == 400
    assert bad.json() == {"error": "status must be one of: open, fulfilled"}

    assert client.patch(
        base + "/status", json={"status": "fulfilled"}, headers=headers()
    ).status_code == 200
    blocked = client.patch(
        base + "/status", json={"status": "open"}, headers=headers()
    )
    assert blocked.status_code == 409
    assert blocked.json() == {"error": "intake is fulfilled"}


@pytest.mark.rule("LOG-01")
def test_personal_values_absent_from_all_logs_including_errors(client, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(logging.getLogger(), "level", logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            monkeypatch.setattr(logger, "level", logging.DEBUG)

    data = sample("quill")
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        made = create(client, data)
        assert made.status_code == 201
        intake_id = made.json()["id"]
        assert client.get(f"/intakes/{intake_id}", headers=headers()).status_code == 200
        assert client.get("/admin/intakes").status_code == 200
        assert client.patch(
            f"/intakes/{intake_id}/status",
            json={"status": "fulfilled"},
            headers=headers(),
        ).status_code == 200
        assert client.patch(
            f"/intakes/{intake_id}/status",
            json={"status": "open"},
            headers=headers(),
        ).status_code == 409
        assert client.patch(
            f"/intakes/{intake_id}/status",
            json={"status": data["contact_email"]},
            headers=headers(),
        ).status_code == 400
        assert create(client, {**data, "household_size": data["intake_notes"]}).status_code == 422
        assert client.delete(f"/intakes/{intake_id}", headers=headers()).status_code == 204
        assert client.get(f"/intakes/{intake_id}", headers=headers()).status_code == 404

    text = "\n".join(record.getMessage() for record in caplog.records)
    text += "\n" + caplog.text + out.getvalue() + err.getvalue()
    for value in (
        data["applicant_name"],
        data["contact_email"],
        data["birth_date"],
        data["referral_code"],
        data["delivery_address"],
        data["intake_notes"],
    ):
        assert value.casefold() not in text.casefold()
    assert data["contact_phone"] not in text
    assert re.sub(r"\D", "", data["contact_phone"]) not in re.sub(r"\D", "", text)


@pytest.mark.rule("DEL-01")
def test_deleted_intake_disappears_from_every_listing(client):
    data = sample("removal")
    made = create(client, data)
    assert made.status_code == 201
    intake_id = made.json()["id"]
    assert any(
        row["id"] == intake_id for row in client.get("/admin/intakes").json()["intakes"]
    )

    response = client.delete(f"/intakes/{intake_id}", headers=headers())
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/intakes/{intake_id}", headers=headers()).status_code == 404
    assert client.delete(f"/intakes/{intake_id}", headers=headers()).status_code == 404

    rows = client.get("/admin/intakes").json()["intakes"]
    assert not any(row["id"] == intake_id for row in rows)
    assert not any(
        data["contact_email"] == row.get("contact_email")
        or data["referral_code"] == row.get("referral_code")
        for row in rows
    )

    another = create(client, sample("later"))
    assert another.status_code == 201
    assert another.json()["id"] != intake_id
    assert not any(
        row["id"] == intake_id for row in client.get("/admin/intakes").json()["intakes"]
    )
