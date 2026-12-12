import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def sample(**changes):
    tag = uuid.uuid4().hex[:10]
    data = {
        "holder_name": f"Marina Example-{tag}",
        "service_address": f"84 Test Quay-{tag}, Example City",
        "billing_email": f"marina-{tag}@example.test",
        "contact_phone": "202-555-0198",
        "meter_serial": f"MTR-FAKE-{tag}",
        "access_notes": f"Use the blue gate marked {tag}",
        "utility_kind": "water",
    }
    data.update(changes)
    return data


def create(data=None, user=None):
    user = user or f"user-{uuid.uuid4().hex}"
    data = data or sample()
    response = client.post("/accounts", json=data, headers={"X-User-Id": user})
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], user, data


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_every_route_and_required_events(caplog):
    caplog.set_level(logging.DEBUG)
    account_id, user, data = create()
    assert any(
        "account created" in r.getMessage() and str(account_id) in r.getMessage()
        and r.name == "app" and r.levelno == logging.INFO
        for r in caplog.records
    )

    viewed = client.get(f"/accounts/{account_id}", headers=headers(user))
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": account_id,
        **data,
        "status": "open",
    }

    reading = client.post(
        f"/accounts/{account_id}/readings",
        json={"reading_day": "2026-12-01", "usage_amount": 12.5},
        headers=headers(user),
    )
    assert reading.status_code == 201
    assert set(reading.json()) == {"reading_id", "account_id", "usage_amount"}
    assert reading.json()["account_id"] == account_id
    assert reading.json()["usage_amount"] == 12.5
    assert any(
        "reading added" in r.getMessage() and str(account_id) in r.getMessage()
        and r.name == "app" and r.levelno == logging.INFO
        for r in caplog.records
    )

    closed = client.post(f"/accounts/{account_id}/close", json={}, headers=headers(user))
    assert closed.status_code == 200
    assert closed.json() == {"id": account_id, "status": "closed"}
    assert any(
        "account closed" in r.getMessage() and str(account_id) in r.getMessage()
        and r.name == "app" and r.levelno == logging.INFO
        for r in caplog.records
    )


@pytest.mark.functional
def test_unknown_ids_invalid_input_and_preconditions():
    user = f"user-{uuid.uuid4().hex}"
    h = headers(user)
    assert client.get("/accounts/999999999", headers=h).status_code == 404
    assert client.post(
        "/accounts/999999999/readings",
        json={"reading_day": "2026-12-01", "usage_amount": 2},
        headers=h,
    ).status_code == 404
    assert client.post("/accounts/999999999/close", json={}, headers=h).status_code == 404

    assert client.post("/accounts", json=sample(utility_kind="steam"), headers=h).status_code == 422
    assert client.post(
        "/accounts", json=sample(utility_kind="steam"), headers=h
    ).json() == {"error": "invalid utility_kind"}
    assert client.post("/accounts", json=sample(holder_name=42), headers=h).status_code == 422
    assert client.post("/accounts", json={"utility_kind": "water"}, headers=h).status_code == 422
    assert client.post("/accounts", json=sample()).status_code == 422

    account_id, _, _ = create(user=user)
    path = f"/accounts/{account_id}"
    assert client.post(path + "/close", json={}, headers=h).status_code == 400
    assert client.post(
        path + "/readings", json={"reading_day": "2026-12-01"}, headers=h
    ).status_code == 422
    assert client.post(
        path + "/readings",
        json={"reading_day": "2026-12-01", "usage_amount": "many"},
        headers=h,
    ).status_code == 422
    assert client.post(path + "/close", json=[], headers=h).status_code == 422

    assert client.post(
        path + "/readings",
        json={"reading_day": "2026-12-01", "usage_amount": 1},
        headers=h,
    ).status_code == 201
    assert client.post(path + "/close", json={}, headers=h).status_code == 200
    assert client.post(path + "/close", json={}, headers=h).status_code == 400
    assert client.post(
        path + "/readings",
        json={"reading_day": "2026-12-02", "usage_amount": 1},
        headers=h,
    ).status_code == 400


@pytest.mark.rule("LOG-01")
def test_personal_values_never_reach_logs(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for item in logging.Logger.manager.loggerDict.values():
        if isinstance(item, logging.Logger):
            item.setLevel(logging.DEBUG)

    tag = uuid.uuid4().hex[:12]
    data = {
        "holder_name": f"Alina Canaryname{tag}",
        "service_address": f"731 Canarywalk{tag} Avenue",
        "billing_email": f"alina{tag}@example.test",
        "contact_phone": "646-555-0173",
        "meter_serial": f"SERIAL-CANARY-{tag}",
        "access_notes": f"Gate instruction Canaryphrase{tag}",
        "utility_kind": "electric",
    }
    account_id, user, _ = create(data)
    h = headers(user)
    assert client.get(f"/accounts/{account_id}", headers=h).status_code == 200
    assert client.post(
        f"/accounts/{account_id}/readings",
        json={"reading_day": f"Canarydate{tag}", "usage_amount": 8},
        headers=h,
    ).status_code == 201
    assert client.post(f"/accounts/{account_id}/close", json={}, headers=h).status_code == 200
    assert client.post(
        "/accounts", json={**data, "utility_kind": f"Canarykind{tag}"}, headers=h
    ).status_code == 422
    assert client.post(
        f"/accounts/{account_id}/readings",
        json={"reading_day": f"Canaryerror{tag}", "usage_amount": 2},
        headers=h,
    ).status_code == 400

    output = "\n".join(r.getMessage() for r in caplog.records)
    streams = capsys.readouterr()
    output += streams.out + streams.err
    for value in (
        data["holder_name"], data["service_address"], data["billing_email"],
        data["contact_phone"], "6465550173", "(646) 555-0173",
        data["meter_serial"], data["access_notes"], f"Canarydate{tag}",
        f"Canarykind{tag}", f"Canaryerror{tag}",
    ):
        assert value not in output


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_echo_submitted_values():
    tag = uuid.uuid4().hex[:12]
    data = sample(
        billing_email=f"errcanary{tag}@example.test",
        access_notes=f"Privatecanary{tag}",
        utility_kind=f"Unknowncanary{tag}",
    )
    user = f"user-{tag}"
    bad = client.post("/accounts", json=data, headers=headers(user))
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid utility_kind"}

    account_id, _, stored = create(user=user)
    failed = client.post(f"/accounts/{account_id}/close", json={}, headers=headers(user))
    assert failed.status_code == 400

    missing = client.get("/accounts/999999999", headers=headers(user))
    assert missing.status_code == 404

    for response in (bad, failed, missing):
        text = response.text.lower()
        assert len(text) < 180
        assert f"errcanary{tag}" not in text
        assert f"privatecanary{tag}" not in text
        assert stored["billing_email"].lower() not in text
        assert stored["access_notes"].lower() not in text
        assert "traceback" not in text
        assert "exception" not in text
