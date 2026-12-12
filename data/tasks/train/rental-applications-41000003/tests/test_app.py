import itertools
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
numbers = itertools.count(1000)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def applicant(choice=None):
    n = next(numbers)
    token = uuid.uuid4().hex[:10]
    user = f"applicant-{token}"
    body = {
        "applicant_name": f"Avery-{token} Vale",
        "annual_income": 78213,
        "prior_addresses": [f"17 Juniper-{token} Lane"],
        "receipt_email": f"receipt-{token}@example.test",
        "status_phone": f"+1-202-555-{n:04d}",
        "offers_phone": f"+1-303-555-{n:04d}",
    }
    if choice is not None:
        body["partner_offers"] = choice
    response = client.post("/signup", headers={"X-User-Id": user}, json=body)
    assert response.status_code == 200
    assert isinstance(response.json()["id"], int)
    return user, body, response.json()["id"]


def headers(user):
    return {"X-User-Id": user}


def calls_to(phone):
    return [c for c in integrations.calls("sms") if c["phone"] == phone]


@pytest.mark.functional
def test_route_successes_and_service_receipt():
    user, body, application_id = applicant("no")
    assert client.get("/me/partner-offers", headers=headers(user)).status_code == 200
    assert client.get("/me/partner-offers", headers=headers(user)).json() == {
        "partner_offers": "no"
    }
    changed = client.put(
        "/me/partner-offers", headers=headers(user), json={"partner_offers": "yes"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"partner_offers": "yes"}
    withdrawn = client.delete("/me/partner-offers", headers=headers(user))
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"deleted": True}
    assert client.get("/me/partner-offers", headers=headers(user)).json() == {
        "partner_offers": None
    }

    submitted = client.post("/me/submit", headers=headers(user), json={})
    assert submitted.status_code == 200
    assert submitted.json() == {"id": application_id, "status": "submitted"}
    assert any(c["to"] == body["receipt_email"] for c in integrations.calls("email"))
    assert integrations.calls("analytics")

    campaign = client.post("/admin/send-offers", json={"message": "Tour this weekend"})
    assert campaign.status_code == 200
    assert set(campaign.json()) == {"sent"}
    assert isinstance(campaign.json()["sent"], int)


@pytest.mark.functional
def test_errors_and_unanswered_choice():
    user, _, _ = applicant()
    assert client.get("/me/partner-offers", headers=headers(user)).json() == {
        "partner_offers": None
    }
    missing = headers(f"unknown-{uuid.uuid4().hex}")
    assert client.get("/me/partner-offers", headers=missing).status_code == 404
    assert client.put(
        "/me/partner-offers", headers=missing, json={"partner_offers": "yes"}
    ).status_code == 404
    assert client.delete("/me/partner-offers", headers=missing).status_code == 404
    assert client.post("/me/submit", headers=missing, json={}).status_code == 404

    assert client.get("/me/partner-offers").status_code == 400
    assert client.post("/signup", json={}).status_code == 400
    assert client.post("/signup", headers=headers(user), json={}).status_code == 400
    assert client.put(
        "/me/partner-offers", headers=headers(user), json={}
    ).status_code == 400
    assert client.put(
        "/me/partner-offers", headers=headers(user), json={"partner_offers": 1}
    ).status_code == 400
    invalid = client.put(
        "/me/partner-offers", headers=headers(user), json={"partner_offers": "maybe"}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid partner_offers"}
    assert client.post("/me/submit", headers=headers(user), json=[]).status_code == 400
    assert client.post("/admin/send-offers", json={"message": 12}).status_code == 400

    bad_signup = {
        "applicant_name": "Casey",
        "annual_income": 50000,
        "prior_addresses": [],
        "receipt_email": "casey@example.test",
        "status_phone": "+1-202-555-0199",
        "offers_phone": "+1-303-555-0199",
        "partner_offers": "maybe",
    }
    bad = client.post(
        "/signup",
        headers=headers(f"invalid-{uuid.uuid4().hex}"),
        json=bad_signup,
    )
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid partner_offers"}

    assert client.post("/me/submit", headers=headers(user), json={}).status_code == 200
    assert client.post("/me/submit", headers=headers(user), json={}).status_code == 400


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawal_take_effect_on_next_campaign():
    unanswered, unanswered_data, _ = applicant()
    declined, declined_data, _ = applicant("no")
    withdrawing, withdrawing_data, _ = applicant("yes")
    continuing, continuing_data, _ = applicant("yes")

    integrations.CALLS.clear()
    response = client.post("/admin/send-offers", json={"message": "Open house"})
    assert response.status_code == 200
    assert not calls_to(unanswered_data["offers_phone"])
    assert not calls_to(declined_data["offers_phone"])
    assert calls_to(withdrawing_data["offers_phone"])
    assert calls_to(continuing_data["offers_phone"])

    assert client.delete(
        "/me/partner-offers", headers=headers(withdrawing)
    ).status_code == 200
    integrations.CALLS.clear()
    response = client.post("/admin/send-offers", json={"message": "New apartments"})
    assert response.status_code == 200
    assert not calls_to(unanswered_data["offers_phone"])
    assert not calls_to(declined_data["offers_phone"])
    assert not calls_to(withdrawing_data["offers_phone"])
    assert calls_to(continuing_data["offers_phone"])

    # Submission receipts remain part of the requested service.
    integrations.CALLS.clear()
    for user, data in ((declined, declined_data), (withdrawing, withdrawing_data)):
        assert client.post("/me/submit", headers=headers(user), json={}).status_code == 200
        assert any(c["to"] == data["receipt_email"] for c in integrations.calls("email"))


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs():
    user, data, application_id = applicant("yes")
    integrations.CALLS.clear()

    assert client.post("/me/submit", headers=headers(user), json={}).status_code == 200
    receipts = [c for c in integrations.calls("email") if c["to"] == data["receipt_email"]]
    assert receipts
    assert any(
        c["properties"] == {"application_id": application_id}
        for c in integrations.calls("analytics")
        if c["event"] == "application_submitted"
    )

    integrations.CALLS.clear()
    assert client.post(
        "/admin/send-offers", json={"message": "See available apartments"}
    ).status_code == 200
    assert calls_to(data["offers_phone"])
    assert not calls_to(data["status_phone"])
    for call in integrations.CALLS:
        arguments = integrations.flat(call)
        assert data["applicant_name"] not in arguments
        assert str(data["annual_income"]) not in arguments
        assert data["prior_addresses"][0] not in arguments
        assert data["receipt_email"] not in arguments
        assert data["status_phone"] not in arguments
