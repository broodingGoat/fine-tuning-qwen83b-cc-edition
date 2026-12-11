import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def person():
    suffix = uuid.uuid4().hex
    user = f"user-{suffix}"
    record = {
        "name": f"Example Name {suffix}",
        "dob": "1987-04-19",
        "drug": f"ExampleDrug-{suffix}",
        "prescriber": f"Dr Example {suffix}",
        "reminder_phone": "202-555-0147",
        "offer_email": f"offers-{suffix}@example.test",
        "delivery": "pickup",
    }
    return user, record


def create(user, record):
    response = client.post("/refills", json=record, headers={"X-User-Id": user})
    assert response.status_code == 201
    return response.json()["id"]


def partner_calls_for(email):
    return [
        call for call in integrations.calls("partner")
        if call.get("data", {}).get("offer_email") == email
    ]


@pytest.mark.functional
def test_route_successes_and_statuses(person):
    user, record = person
    headers = {"X-User-Id": user}
    rid = create(user, record)

    viewed = client.get(f"/refills/{rid}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json()["status"] == "pending"

    preference = client.put(
        "/me/preferences", json={"partner_offers": True}, headers=headers
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    job = client.post("/admin/partner-offers", json={"campaign": "spring"})
    assert job.status_code == 200
    assert isinstance(job.json()["sent"], int)

    completed = client.post(f"/refills/{rid}/complete", headers=headers)
    assert completed.status_code == 200
    assert completed.json() == {"id": rid, "status": "complete"}
    assert any(c["phone"] == record["reminder_phone"] for c in integrations.calls("sms"))


@pytest.mark.functional
def test_errors(person):
    user, record = person
    headers = {"X-User-Id": user}
    rid = create(user, record)

    assert client.get("/refills/999999999", headers=headers).status_code == 404
    assert client.post("/refills/999999999/complete", headers=headers).status_code == 404

    missing = dict(record)
    del missing["drug"]
    assert client.post("/refills", json=missing, headers=headers).status_code == 422
    assert client.put(
        "/me/preferences", json={"partner_offers": "yes"}, headers=headers
    ).status_code == 422
    assert client.post(
        "/admin/partner-offers", json={"campaign": 12}
    ).status_code == 422

    invalid = dict(record, delivery="drone")
    bad = client.post("/refills", json=invalid, headers=headers)
    assert bad.status_code == 400
    assert bad.json() == {"error": "delivery must be one of: pickup, courier"}

    assert client.post(f"/refills/{rid}/complete", headers=headers).status_code == 200
    again = client.post(f"/refills/{rid}/complete", headers=headers)
    assert again.status_code == 400
    assert isinstance(again.json(), dict)


@pytest.mark.rule("CON-01")
def test_offers_need_current_yes(person):
    user, record = person
    headers = {"X-User-Id": user}
    create(user, record)
    email = record["offer_email"]

    client.post("/admin/partner-offers", json={"campaign": "first"})
    assert not partner_calls_for(email)

    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=headers
    ).status_code == 200
    client.post("/admin/partner-offers", json={"campaign": "second"})
    assert not partner_calls_for(email)

    client.put("/me/preferences", json={"partner_offers": True}, headers=headers)
    client.post("/admin/partner-offers", json={"campaign": "third"})
    assert len(partner_calls_for(email)) == 1

    client.put("/me/preferences", json={"partner_offers": False}, headers=headers)
    client.post("/admin/partner-offers", json={"campaign": "fourth"})
    assert len(partner_calls_for(email)) == 1


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_own_fields(person):
    user, record = person
    headers = {"X-User-Id": user}
    rid = create(user, record)
    client.put("/me/preferences", json={"partner_offers": True}, headers=headers)
    client.post("/admin/partner-offers", json={"campaign": "weekend"})
    matches = partner_calls_for(record["offer_email"])
    assert len(matches) == 1
    assert matches[0] == {
        "service": "partner",
        "partner": "refill_rewards",
        "data": {"offer_email": record["offer_email"], "campaign": "weekend"},
    }

    client.post(f"/refills/{rid}/complete", headers=headers)
    texts = [c for c in integrations.calls("sms") if c["phone"] == record["reminder_phone"]]
    assert len(texts) == 1
    assert texts[0]["service"] == "sms"
    assert "complete" in texts[0]["text"].lower()
    for value in (record["name"], record["dob"], record["drug"], record["prescriber"],
                  record["offer_email"]):
        assert value not in texts[0]["text"]


@pytest.mark.rule("MIN-01")
def test_refill_view_contains_only_display_fields(person):
    user, record = person
    rid = create(user, record)
    response = client.get(f"/refills/{rid}", headers={"X-User-Id": user})
    assert response.status_code == 200
    assert response.json() == {
        "id": rid,
        "drug": record["drug"],
        "prescriber": record["prescriber"],
        "delivery": "pickup",
        "status": "pending",
    }
