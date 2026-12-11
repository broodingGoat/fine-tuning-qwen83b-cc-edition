import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def headers():
    return {"X-User-Id": str(uuid.uuid4())}


def receipt(email="rider@example.test"):
    return {
        "rider_name": "Example Rider",
        "pickup": "North Station",
        "dropoff": "South Pier",
        "email": email,
        "fare_class": "standard",
    }


@pytest.mark.functional
def test_routes_and_status_codes(client):
    h = headers()
    created = client.post("/receipts", headers=h, json=receipt())
    assert created.status_code == 200
    rid = created.json()["id"]
    assert isinstance(rid, int)

    viewed = client.get(f"/receipts/{rid}", headers=h)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": rid, **receipt(), "sent": False}

    initial = client.get("/preferences", headers=h)
    assert initial.status_code == 200
    assert initial.json() == {"offers_email": False}

    changed = client.post("/preferences", headers=h, json={"offers_email": True})
    assert changed.status_code == 200
    assert changed.json() == {"offers_email": True}

    offer = client.post("/offers/send", headers=h, json={})
    assert offer.status_code == 200
    assert offer.json() == {"status": "sent"}
    assert any(c["to"] == "rider@example.test" for c in integrations.calls("email"))

    sent = client.post(f"/receipts/{rid}/send", headers=h, json={})
    assert sent.status_code == 200
    assert sent.json() == {"id": rid, "status": "sent"}
    assert client.get(f"/receipts/{rid}", headers=h).json()["sent"] is True

    deleted = client.delete("/account", headers=h)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": h["X-User-Id"], "status": "deleted"}
    assert client.get(f"/receipts/{rid}", headers=h).status_code == 404
    assert client.get("/preferences", headers=h).json() == {"offers_email": False}


@pytest.mark.functional
def test_validation_unknown_ids_and_preconditions(client):
    h = headers()
    assert client.get("/receipts/999999999", headers=h).status_code == 404
    assert client.post("/receipts/999999999/send", headers=h, json={}).status_code == 404

    assert client.post("/receipts", headers=h, json={"rider_name": "Only name"}).status_code == 422
    assert client.post("/receipts", headers=h, json={**receipt(), "email": 17}).status_code == 422
    invalid = client.post("/receipts", headers=h, json={**receipt(), "fare_class": "first"})
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "fare_class must be one of: standard, business"}

    assert client.post("/preferences", headers=h, json={}).status_code == 422
    assert client.post("/preferences", headers=h, json={"offers_email": "yes"}).status_code == 422
    assert client.post("/offers/send", headers=h, json=[]).status_code == 422
    assert client.post("/offers/send", headers=h, json={}).status_code == 400

    rid = client.post("/receipts", headers=h, json=receipt()).json()["id"]
    assert client.post(f"/receipts/{rid}/send", headers=h, json=[]).status_code == 422
    assert client.post(f"/receipts/{rid}/send", headers=h, json={}).status_code == 200
    again = client.post(f"/receipts/{rid}/send", headers=h, json={})
    assert again.status_code == 400
    assert isinstance(again.json().get("error"), str)


@pytest.mark.rule("ERR-01")
def test_error_response_does_not_expose_receipt_details(client):
    h = headers()
    details = receipt("error-canary-781@example.test")
    details["rider_name"] = "Error Canary Rider 781"
    details["pickup"] = "Canary Pickup 781"
    rid = client.post("/receipts", headers=h, json=details).json()["id"]
    assert client.post(f"/receipts/{rid}/send", headers=h, json={}).status_code == 200
    failed = client.post(f"/receipts/{rid}/send", headers=h, json={})
    assert failed.status_code == 400
    text = failed.text
    for value in (details["email"], details["rider_name"], details["pickup"]):
        assert value not in text
    assert failed.json() == {"error": "receipt already sent"}


@pytest.mark.rule("CON-01")
def test_offers_require_yes_and_stop_after_withdrawal(client):
    h = headers()
    email = "choice-canary-781@example.test"
    client.post("/receipts", headers=h, json=receipt(email))

    assert client.get("/preferences", headers=h).json() == {"offers_email": False}
    assert client.post("/offers/send", headers=h, json={}).json() == {"status": "skipped"}
    assert integrations.calls("email") == []

    assert client.post("/preferences", headers=h, json={"offers_email": True}).status_code == 200
    assert client.post("/offers/send", headers=h, json={}).json() == {"status": "sent"}
    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0]["to"] == email

    assert client.post("/preferences", headers=h, json={"offers_email": False}).status_code == 200
    assert client.get("/preferences", headers=h).json() == {"offers_email": False}
    before = len(integrations.calls("email"))
    assert client.post("/offers/send", headers=h, json={}).json() == {"status": "skipped"}
    assert len(integrations.calls("email")) == before

    other = headers()
    client.post("/receipts", headers=other, json=receipt("other-choice@example.test"))
    assert client.post("/offers/send", headers=other, json={}).json() == {"status": "skipped"}
    assert len(integrations.calls("email")) == before
