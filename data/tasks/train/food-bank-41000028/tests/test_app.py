import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
sequence = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def details(**changes):
    n = next(sequence)
    data = {
        "name": f"Client {n}",
        "email": f"client{n}@example.test",
        "mobile_phone": f"202-555-{n:04d}",
        "household_size": 3,
        "income": 87321,
        "address": f"{n} Sample Street",
    }
    data.update(changes)
    return data


def headers(user):
    return {"X-User-Id": user}


def signup(data=None):
    user = f"client-user-{next(sequence)}"
    data = details() if data is None else data
    response = client.post("/signup", headers=headers(user), json=data)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert isinstance(response.json()["id"], str)
    return user, data


@pytest.mark.functional
def test_routes_and_service_messages():
    user, person = signup(details(sms_promotions=False))

    first = client.post("/me/pickups", headers=headers(user), json={"slot": "morning"})
    assert first.status_code == 200
    assert first.json() == {"confirmed": True, "slot": "morning"}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": person["email"],
        "subject": "Pickup confirmed",
        "body": "Your morning pickup is confirmed.",
    }]

    changed = client.patch("/me", headers=headers(user), json={"sms_promotions": True})
    assert changed.status_code == 200
    assert changed.json() == {"sms_promotions": True}

    campaign = client.post("/admin/promotions", json={"message": "Pickup news"})
    assert campaign.status_code == 200
    assert set(campaign.json()) == {"sent"}
    assert campaign.json()["sent"] == len(integrations.calls("sms"))
    assert any(
        call["phone"] == person["mobile_phone"] and "Pickup news" in call["text"]
        for call in integrations.calls("sms")
    )

    withdrawn = client.patch("/me", headers=headers(user), json={"sms_promotions": False})
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"sms_promotions": False}

    another, other_person = signup(details(sms_promotions=False))
    confirmation = client.post(
        "/me/pickups", headers=headers(another), json={"slot": "afternoon"}
    )
    assert confirmation.status_code == 200
    assert confirmation.json() == {"confirmed": True, "slot": "afternoon"}
    assert integrations.calls("email")[-1]["to"] == other_person["email"]


@pytest.mark.functional
def test_unknown_client_and_invalid_inputs():
    unknown = f"unknown-{next(sequence)}"
    assert client.patch(
        "/me", headers=headers(unknown), json={"sms_promotions": False}
    ).status_code == 404
    assert client.post(
        "/me/pickups", headers=headers(unknown), json={"slot": "morning"}
    ).status_code == 404

    user, _ = signup()
    assert client.post("/signup", headers=headers(user), json=details()).status_code == 409
    assert client.post(
        "/signup", headers=headers(f"bad-{next(sequence)}"),
        json=details(household_size="three"),
    ).status_code == 400
    assert client.post("/signup", json=details()).status_code == 400
    assert client.patch(
        "/me", headers=headers(user), json={"sms_promotions": "no"}
    ).status_code == 400
    assert client.patch("/me", headers=headers(user), json={}).status_code == 400
    assert client.post(
        "/me/pickups", headers=headers(user), json={"slot": 3}
    ).status_code == 400

    bad_slot = client.post(
        "/me/pickups", headers=headers(user), json={"slot": "evening"}
    )
    assert bad_slot.status_code == 400
    assert bad_slot.json() == {"error": "slot must be one of: morning, afternoon"}

    assert client.post("/admin/promotions", json={"message": 4}).status_code == 400
    assert client.post("/admin/promotions", json={}).status_code == 400
    assert client.post(
        "/me/pickups", headers=headers(user), json={"slot": "morning"}
    ).status_code == 200
    assert client.post(
        "/me/pickups", headers=headers(user), json={"slot": "afternoon"}
    ).status_code == 409


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_immediate_withdrawal():
    _, unanswered = signup()
    _, declined = signup(details(sms_promotions=False))
    withdrawing_user, withdrawing = signup(details(sms_promotions=True))
    _, remaining = signup(details(sms_promotions=True))

    run = client.post("/admin/promotions", json={"message": "Food bank news"})
    assert run.status_code == 200
    first_phones = [call["phone"] for call in integrations.calls("sms")]
    assert run.json() == {"sent": len(first_phones)}
    assert withdrawing["mobile_phone"] in first_phones
    assert remaining["mobile_phone"] in first_phones
    assert unanswered["mobile_phone"] not in first_phones
    assert declined["mobile_phone"] not in first_phones

    withdrawal = client.patch(
        "/me", headers=headers(withdrawing_user), json={"sms_promotions": False}
    )
    assert withdrawal.status_code == 200
    assert withdrawal.json() == {"sms_promotions": False}

    integrations.CALLS.clear()
    next_run = client.post("/admin/promotions", json={"message": "More news"})
    assert next_run.status_code == 200
    next_phones = [call["phone"] for call in integrations.calls("sms")]
    assert next_run.json() == {"sent": len(next_phones)}
    assert remaining["mobile_phone"] in next_phones
    assert withdrawing["mobile_phone"] not in next_phones
    assert unanswered["mobile_phone"] not in next_phones
    assert declined["mobile_phone"] not in next_phones


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs():
    person = details(
        name="Cedar Canary",
        address="7842 Juniper Canary Lane",
        household_size=7,
        income=87321,
        sms_promotions=True,
    )
    user, person = signup(person)
    assert client.post(
        "/me/pickups", headers=headers(user), json={"slot": "afternoon"}
    ).status_code == 200
    assert client.post(
        "/admin/promotions", json={"message": "Community pickup news"}
    ).status_code == 200

    emails = [c for c in integrations.calls("email") if c["to"] == person["email"]]
    texts = [
        c for c in integrations.calls("sms")
        if c["phone"] == person["mobile_phone"]
    ]
    assert len(emails) == len(texts) == 1
    assert emails[0]["subject"] == "Pickup confirmed"
    assert emails[0]["body"] == "Your afternoon pickup is confirmed."
    assert texts[0]["text"] == "Community pickup news"

    for call in integrations.CALLS:
        exposed = integrations.flat(call)
        assert person["address"] not in exposed
        assert person["name"] not in exposed
        assert str(person["income"]) not in exposed
    assert person["mobile_phone"] not in integrations.flat(emails[0])
    assert person["email"] not in integrations.flat(texts[0])
