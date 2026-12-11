import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
_counter = 0


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def make_rsvp(**changes):
    global _counter
    _counter += 1
    n = _counter
    data = {
        "guest_name": f"Guest {n}",
        "email": f"guest{n}@example.test",
        "reminder_phone": f"202-555-{n:04d}",
        "street_address": f"{n} Example Lane",
        "city": f"Exampletown-{n}",
        "dietary_needs": f"No peanuts, note {n}",
        "meal_choice": "vegan",
    }
    data.update(changes)
    user = f"user-{n}"
    response = client.post("/rsvps", json=data, headers={"X-User-Id": user})
    assert response.status_code == 200
    return response.json()["id"], user, data


def headers(user):
    return {"X-User-Id": user}


def email_calls_for(address):
    return [call for call in integrations.calls("email") if call["to"] == address]


def partner_calls_for(city):
    return [
        call for call in integrations.calls("partner")
        if city in repr(call["data"])
    ]


@pytest.mark.functional
def test_create_read_and_admin_list():
    ident, user, data = make_rsvp()
    response = client.get(f"/rsvps/{ident}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "id": ident, **data,
        "partner_offers": False,
        "wedding_updates": False,
        "status": "draft",
    }
    listing = client.get("/admin/rsvps")
    assert listing.status_code == 200
    assert {
        "id": ident, "guest_name": data["guest_name"],
        "city": data["city"], "status": "draft",
    } in listing.json()["rsvps"]


@pytest.mark.functional
def test_partial_choices_both_choices_and_bad_input():
    ident, user, _ = make_rsvp()
    url = f"/rsvps/{ident}/choices"
    first = client.patch(url, json={"partner_offers": True}, headers=headers(user))
    assert first.status_code == 200
    assert first.json() == {
        "id": ident, "partner_offers": True, "wedding_updates": False
    }
    read = client.get(f"/rsvps/{ident}", headers=headers(user))
    assert read.status_code == 200
    assert read.json()["wedding_updates"] is False

    both = client.patch(
        url,
        json={"partner_offers": False, "wedding_updates": True},
        headers=headers(user),
    )
    assert both.status_code == 200
    assert both.json() == {
        "id": ident, "partner_offers": False, "wedding_updates": True
    }
    assert client.patch(
        url, json={"partner_offers": "yes"}, headers=headers(user)
    ).status_code == 400


@pytest.mark.functional
def test_confirm_without_body_and_precondition():
    ident, user, _ = make_rsvp()
    url = f"/rsvps/{ident}/confirm"
    response = client.post(url, headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"id": ident, "status": "confirmed"}
    assert client.post(url, headers=headers(user)).status_code == 400


@pytest.mark.functional
def test_offers_delete_and_validation():
    ident, user, data = make_rsvp()
    assert client.patch(
        f"/rsvps/{ident}/choices",
        json={"partner_offers": True, "wedding_updates": True},
        headers=headers(user),
    ).status_code == 200
    sent = client.post("/admin/offers")
    assert sent.status_code == 200
    assert isinstance(sent.json()["emails_sent"], int)
    assert isinstance(sent.json()["partners_shared"], int)
    assert email_calls_for(data["email"])
    assert partner_calls_for(data["city"])

    removed = client.delete(f"/rsvps/{ident}", headers=headers(user))
    assert removed.status_code == 200
    assert removed.json() == {"id": ident, "status": "deleted"}
    assert client.get(f"/rsvps/{ident}", headers=headers(user)).status_code == 404
    assert client.get("/rsvps/999999999", headers=headers(user)).status_code == 404

    assert client.post(
        "/rsvps", json={"guest_name": "Incomplete"}, headers=headers(user)
    ).status_code == 400
    assert client.post(
        "/rsvps", json={**data, "city": 17}, headers=headers(user)
    ).status_code == 400
    invalid = client.post(
        "/rsvps", json={**data, "meal_choice": "pasta"}, headers=headers(user)
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid meal_choice"}


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_stop_next_job():
    _, _, unanswered = make_rsvp()
    declined_id, declined_user, declined = make_rsvp()
    changed_id, changed_user, changed = make_rsvp()
    assert client.patch(
        f"/rsvps/{declined_id}/choices",
        json={"partner_offers": False, "wedding_updates": False},
        headers=headers(declined_user),
    ).status_code == 200

    assert client.post("/admin/offers").status_code == 200
    for data in (unanswered, declined, changed):
        assert not email_calls_for(data["email"])
        assert not partner_calls_for(data["city"])

    assert client.patch(
        f"/rsvps/{changed_id}/choices",
        json={"partner_offers": True, "wedding_updates": True},
        headers=headers(changed_user),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers").status_code == 200
    assert email_calls_for(changed["email"])
    assert partner_calls_for(changed["city"])

    assert client.patch(
        f"/rsvps/{changed_id}/choices",
        json={"partner_offers": False, "wedding_updates": False},
        headers=headers(changed_user),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers").status_code == 200
    for data in (unanswered, declined, changed):
        assert not email_calls_for(data["email"])
        assert not partner_calls_for(data["city"])


@pytest.mark.rule("CON-01")
def test_each_choice_controls_its_own_job():
    ident, user, data = make_rsvp()
    url = f"/rsvps/{ident}/choices"
    assert client.patch(
        url, json={"partner_offers": True}, headers=headers(user)
    ).status_code == 200
    assert client.post("/admin/offers").status_code == 200
    assert partner_calls_for(data["city"])
    assert not email_calls_for(data["email"])

    assert client.patch(
        url,
        json={"partner_offers": False, "wedding_updates": True},
        headers=headers(user),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers").status_code == 200
    assert email_calls_for(data["email"])
    assert not partner_calls_for(data["city"])


@pytest.mark.rule("PUR-01")
def test_offer_services_receive_only_their_job_fields():
    ident, user, data = make_rsvp(
        guest_name="Canary Guest Seventeen",
        reminder_phone="202-555-9917",
        street_address="9917 Canary Terrace",
        dietary_needs="Canary sesame restriction",
        city="Canary-City-9917",
        email="canary9917@example.test",
    )
    assert client.patch(
        f"/rsvps/{ident}/choices",
        json={"partner_offers": True, "wedding_updates": True},
        headers=headers(user),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers").status_code == 200
    emails = email_calls_for(data["email"])
    partners = partner_calls_for(data["city"])
    assert emails and partners

    for call in integrations.CALLS:
        text = integrations.flat(call)
        for forbidden in (
            data["guest_name"], data["reminder_phone"],
            data["street_address"], data["dietary_needs"],
        ):
            assert forbidden not in text
    for call in partners:
        assert call["partner"] == "nearby-offers"
        assert data["email"] not in integrations.flat(call)


@pytest.mark.rule("DEL-01")
def test_deleted_rsvp_disappears_from_listing_and_later_jobs():
    ident, user, data = make_rsvp()
    assert client.patch(
        f"/rsvps/{ident}/choices",
        json={"partner_offers": True, "wedding_updates": True},
        headers=headers(user),
    ).status_code == 200
    assert client.delete(f"/rsvps/{ident}", headers=headers(user)).status_code == 200

    listing = client.get("/admin/rsvps")
    assert listing.status_code == 200
    assert all(entry["id"] != ident for entry in listing.json()["rsvps"])
    assert client.get(f"/rsvps/{ident}", headers=headers(user)).status_code == 404

    integrations.CALLS.clear()
    assert client.post("/admin/offers").status_code == 200
    assert not email_calls_for(data["email"])
    assert not partner_calls_for(data["city"])
