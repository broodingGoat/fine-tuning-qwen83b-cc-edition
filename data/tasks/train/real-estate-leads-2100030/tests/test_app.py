import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def headers():
    return {"X-User-Id": f"agent-{uuid.uuid4().hex}"}


def create(h, name="Morgan Vale", phone="202-555-0147"):
    return client.post(
        "/leads",
        headers=h,
        json={"name": name, "budget": 475000, "phone": phone},
    )


@pytest.mark.functional
def test_route_successes_and_account_deletion():
    h = headers()
    made = create(h)
    assert made.status_code == 201
    lead_id = made.json()["id"]
    assert isinstance(lead_id, int)

    viewed = client.get(f"/leads/{lead_id}", headers=h)
    assert viewed.status_code == 200
    assert viewed.json()["name"] == "Morgan Vale"
    assert viewed.json()["budget"] == 475000
    assert viewed.json()["stage"] == "new"

    listing = client.get("/leads", headers=h)
    assert listing.status_code == 200
    assert any(row["id"] == lead_id for row in listing.json()["leads"])

    changed = client.patch(
        f"/leads/{lead_id}/stage", headers=h, json={"stage": "contacted"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": lead_id, "stage": "contacted"}

    deleted = client.delete("/account", headers=h)
    assert deleted.status_code == 204
    assert deleted.content == b""
    empty = client.get("/leads", headers=h)
    assert empty.status_code == 200
    assert empty.json() == {"leads": []}
    assert client.get(f"/leads/{lead_id}", headers=h).status_code == 404


@pytest.mark.functional
def test_unknown_id_and_input_errors():
    h = headers()
    assert client.get("/leads/999999999", headers=h).status_code == 404
    assert (
        client.patch(
            "/leads/999999999/stage", headers=h, json={"stage": "closed"}
        ).status_code
        == 404
    )

    assert client.post(
        "/leads", headers=h, json={"name": "Morgan", "budget": 100}
    ).status_code == 422
    assert client.post(
        "/leads",
        headers=h,
        json={"name": "Morgan", "budget": "100", "phone": "202-555-0147"},
    ).status_code == 422

    lead_id = create(h).json()["id"]
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=h, json={}
    ).status_code == 422
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=h, json={"stage": 3}
    ).status_code == 422
    invalid = client.patch(
        f"/leads/{lead_id}/stage", headers=h, json={"stage": "touring"}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid stage"}
    assert client.get("/leads").status_code == 422


@pytest.mark.functional
def test_closed_lead_precondition():
    h = headers()
    lead_id = create(h).json()["id"]
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=h, json={"stage": "closed"}
    ).status_code == 200
    blocked = client.patch(
        f"/leads/{lead_id}/stage", headers=h, json={"stage": "contacted"}
    )
    assert blocked.status_code == 400
    assert isinstance(blocked.json().get("error"), str)


@pytest.mark.rule("MIN-01")
def test_dashboard_views_have_only_their_requested_fields():
    h = headers()
    lead_id = create(h, name="Elara Listing", phone="303-555-0186").json()["id"]
    expected = {
        "id": lead_id,
        "name": "Elara Listing",
        "budget": 475000,
        "stage": "new",
    }
    detail = client.get(f"/leads/{lead_id}", headers=h)
    listing = client.get("/leads", headers=h)
    assert detail.status_code == listing.status_code == 200
    assert detail.json() == expected
    assert listing.json() == {"leads": [expected]}


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_lead_details_or_bad_values():
    h = headers()
    name = "Aster Uniqueview"
    phone = "404-555-0168"
    lead_id = create(h, name=name, phone=phone).json()["id"]

    invalid_value = "404-555-0168-unlisted"
    invalid = client.patch(
        f"/leads/{lead_id}/stage",
        headers=h,
        json={"stage": invalid_value},
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid stage"}

    client.patch(f"/leads/{lead_id}/stage", headers=h, json={"stage": "closed"})
    blocked = client.patch(
        f"/leads/{lead_id}/stage", headers=h, json={"stage": "contacted"}
    )
    assert blocked.status_code == 400

    unknown = client.get("/leads/999999999", headers=h)
    assert unknown.status_code == 404

    for response in (invalid, blocked, unknown):
        body = response.text
        assert len(body) < 160
        assert name not in body
        assert phone not in body
        assert re.sub(r"\D", "", phone) not in re.sub(r"\D", "", body)
        assert invalid_value not in body
        assert "Traceback" not in body


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_log_lead_values(caplog, capsys):
    h = headers()
    name = "Citrine Specialview"
    phone = "616-555-0192"
    with caplog.at_level(logging.DEBUG):
        for logger_name in list(logging.root.manager.loggerDict):
            logging.getLogger(logger_name).setLevel(logging.DEBUG)
        logging.getLogger().setLevel(logging.DEBUG)

        lead_id = create(h, name=name, phone=phone).json()["id"]
        client.get(f"/leads/{lead_id}", headers=h)
        client.get("/leads", headers=h)
        client.patch(
            f"/leads/{lead_id}/stage", headers=h, json={"stage": "closed"}
        )
        client.delete("/account", headers=h)

    streams = capsys.readouterr()
    output = caplog.text + streams.out + streams.err
    assert name not in output
    assert phone not in output
    assert re.sub(r"\D", "", phone) not in re.sub(r"\D", "", output)
