from itertools import count
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


_phone_numbers = count(100)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return "guest-" + uuid.uuid4().hex


def headers(user_id):
    return {"X-User-Id": user_id}


def rsvp(client, user_id, *, offers=None, suffix="one"):
    data = {
        "guest_name": "Robin " + suffix,
        "email": f"robin-{suffix}@example.test",
        "phone": f"202-555-{next(_phone_numbers):04d}",
        "dietary_needs": "SesameFree_" + suffix,
        "mailing_address": "87 Lantern Walk, Example City " + suffix,
    }
    if offers is not None:
        data["venue_offers"] = offers
    response = client.post("/rsvp", json=data, headers=headers(user_id))
    assert response.status_code == 200
    return data, response.json()


def run_job(client, *user_ids):
    response = client.post(
        "/admin/notifications/run", json={"user_ids": list(user_ids)}
    )
    assert response.status_code == 200
    return response.json()


def offer_calls():
    return [
        call
        for call in integrations.calls("email")
        if "offer" in call["subject"].lower()
    ]


@pytest.mark.functional
def test_rsvp_and_selected_notification_run(client):
    chosen, other = identity(), identity()
    data, result = rsvp(client, chosen, offers=True, suffix="selected")
    assert result == {**data, "venue_offers": True}
    assert client.get("/rsvp", headers=headers(chosen)).json() == result

    other_data, _ = rsvp(client, other, offers=True, suffix="unselected")
    assert run_job(client, chosen, "unknown-" + uuid.uuid4().hex) == {
        "reminder_emails_sent": 1,
        "reminder_texts_sent": 1,
        "offer_emails_sent": 1,
    }
    assert len(integrations.calls("email")) == 2
    assert all(c["to"] == data["email"] for c in integrations.calls("email"))
    assert integrations.calls("sms")[0]["phone"] == data["phone"]
    assert not any(
        c.get("to") == other_data["email"] for c in integrations.CALLS
    )
    assert run_job(client, "missing-" + uuid.uuid4().hex) == {
        "reminder_emails_sent": 0,
        "reminder_texts_sent": 0,
        "offer_emails_sent": 0,
    }


@pytest.mark.functional
def test_preference_routes_and_missing_rsvp(client):
    user_id = identity()
    assert client.get("/rsvp", headers=headers(user_id)).status_code == 404
    preference_url = "/preferences/venue-offers"
    assert client.get(preference_url, headers=headers(user_id)).json() == {
        "venue_offers": False
    }
    response = client.put(
        preference_url, json={"venue_offers": True}, headers=headers(user_id)
    )
    assert response.status_code == 200
    assert response.json() == {"venue_offers": True}
    assert client.get(preference_url, headers=headers(user_id)).json() == {
        "venue_offers": True
    }


@pytest.mark.rule("CON-01")
def test_unanswered_and_declined_choices_do_not_trigger_offers(client):
    unanswered, declined = identity(), identity()
    first, _ = rsvp(client, unanswered, suffix="unanswered")
    second, _ = rsvp(client, declined, offers=False, suffix="declined")

    assert run_job(client, unanswered, declined) == {
        "reminder_emails_sent": 2,
        "reminder_texts_sent": 2,
        "offer_emails_sent": 0,
    }
    assert offer_calls() == []
    assert sorted(c["to"] for c in integrations.calls("email")) == sorted(
        [first["email"], second["email"]]
    )


@pytest.mark.rule("CON-01")
def test_change_of_choice_applies_to_next_run(client):
    user_id = identity()
    data, _ = rsvp(client, user_id, suffix="changing")
    url = "/preferences/venue-offers"

    assert client.put(
        url, json={"venue_offers": True}, headers=headers(user_id)
    ).json() == {"venue_offers": True}
    assert run_job(client, user_id)["offer_emails_sent"] == 1
    assert len(offer_calls()) == 1
    assert offer_calls()[0]["to"] == data["email"]

    integrations.CALLS.clear()
    assert client.put(
        url, json={"venue_offers": False}, headers=headers(user_id)
    ).json() == {"venue_offers": False}
    assert client.get(url, headers=headers(user_id)).json() == {
        "venue_offers": False
    }
    assert run_job(client, user_id)["offer_emails_sent"] == 0
    assert offer_calls() == []
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("sms")) == 1


@pytest.mark.rule("PUR-01")
def test_outside_messages_use_their_respective_contact_details(client):
    user_id = identity()
    data, _ = rsvp(client, user_id, offers=True, suffix="purpose")
    run_job(client, user_id)

    emails = integrations.calls("email")
    texts = integrations.calls("sms")
    assert len(emails) == 2
    assert len(texts) == 1
    assert all(c["to"] == data["email"] for c in emails)
    assert texts[0]["phone"] == data["phone"]

    for call in integrations.CALLS:
        rendered = integrations.flat(call)
        assert data["dietary_needs"] not in rendered
        assert data["mailing_address"] not in rendered
    for call in emails:
        assert data["phone"] not in integrations.flat(call)
    for call in texts:
        assert data["email"] not in integrations.flat(call)
    assert len(offer_calls()) == 1
    assert data["guest_name"] in offer_calls()[0]["body"]
    assert "Ask us about nearby rooms." in offer_calls()[0]["body"]


@pytest.mark.rule("PUR-01")
def test_one_guests_notification_does_not_carry_anothers_details(client):
    selected, not_selected = identity(), identity()
    selected_data, _ = rsvp(client, selected, offers=True, suffix="target")
    other_data, _ = rsvp(client, not_selected, offers=True, suffix="bystander")
    run_job(client, selected)

    assert integrations.CALLS
    for call in integrations.CALLS:
        rendered = integrations.flat(call)
        for field in (
            "guest_name",
            "email",
            "phone",
            "dietary_needs",
            "mailing_address",
        ):
            assert other_data[field] not in rendered
    assert any(c["to"] == selected_data["email"] for c in offer_calls())
