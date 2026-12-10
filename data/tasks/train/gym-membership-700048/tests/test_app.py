import re

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def booking_data(tag="one"):
    return {
        "class_id": "spin-48",
        "name": f"Sample Member {tag}",
        "email": f"member-{tag}@example.test",
        "phone": "+1 202-555-0148",
        "birth_date": "1992-04-18",
    }


def create(user="member-48", tag="one"):
    response = client.post("/bookings", headers=headers(user), json=booking_data(tag))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.functional
def test_booking_crud_and_ownership():
    made = create()
    booking_id = made["booking_id"]
    assert {key: made[key] for key in booking_data()} == booking_data()
    assert made["status"] == "booked"

    listing = client.get("/bookings", headers=headers("member-48"))
    assert listing.status_code == 200
    assert any(item["booking_id"] == booking_id for item in listing.json())

    other = client.get(f"/bookings/{booking_id}", headers=headers("another-member"))
    assert other.status_code == 404

    changed = client.patch(
        f"/bookings/{booking_id}",
        headers=headers("member-48"),
        json={"class_id": "yoga-48", "name": "Updated Member"},
    )
    assert changed.status_code == 200
    assert changed.json()["class_id"] == "yoga-48"
    assert changed.json()["name"] == "Updated Member"
    assert client.get(f"/bookings/{booking_id}", headers=headers("member-48")).json()["class_id"] == "yoga-48"

    deleted = client.delete(f"/bookings/{booking_id}", headers=headers("member-48"))
    assert deleted.status_code == 200
    assert deleted.json() == {"booking_id": booking_id, "deleted": True}
    assert client.get(f"/bookings/{booking_id}", headers=headers("member-48")).status_code == 404


@pytest.mark.functional
def test_confirmation_and_reminder():
    made = create(tag="messages")
    booking_id = made["booking_id"]
    email_calls = integrations.calls("email")
    assert len(email_calls) == 1
    assert email_calls[0]["to"] == booking_data("messages")["email"]
    assert "spin-48" in email_calls[0]["body"]
    assert str(booking_id) in email_calls[0]["body"]

    response = client.post(
        f"/bookings/{booking_id}/reminder",
        headers=headers("member-48"),
        json={},
    )
    assert response.status_code == 200
    assert response.json() == {"booking_id": booking_id, "sent": True}
    sms_calls = integrations.calls("sms")
    assert len(sms_calls) == 1
    assert sms_calls[0]["phone"] == booking_data("messages")["phone"]
    assert "spin-48" in sms_calls[0]["text"]
    assert str(booking_id) in sms_calls[0]["text"]


@pytest.mark.rule("PUR-01")
def test_each_outside_service_receives_data_for_its_job():
    details = booking_data("purpose48")
    made = create(tag="purpose48")
    booking_id = made["booking_id"]
    reminder = client.post(
        f"/bookings/{booking_id}/reminder",
        headers=headers("member-48"),
        json={},
    )
    assert reminder.status_code == 200
    assert client.delete(f"/bookings/{booking_id}", headers=headers("member-48")).status_code == 200

    emails = integrations.calls("email")
    texts = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert emails and texts and analytics

    for call in emails:
        rendered = integrations.flat(call)
        assert details["phone"] not in rendered
        assert re.sub(r"\D", "", details["phone"]) not in re.sub(r"\D", "", rendered)
        assert details["birth_date"] not in rendered
    for call in texts:
        rendered = integrations.flat(call)
        assert details["email"] not in rendered
        assert details["birth_date"] not in rendered
    for call in analytics:
        rendered = integrations.flat(call)
        for value in (details["name"], details["email"], details["phone"], details["birth_date"]):
            assert value not in rendered
        assert re.sub(r"\D", "", details["phone"]) not in re.sub(r"\D", "", rendered)


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_bookings_have_unrevealing_errors():
    canary = "1992-04-18-private-member-48@example.test"
    response = client.post(
        "/bookings",
        headers=headers("member-48"),
        json={**booking_data("bad"), "birth_date": canary},
    )
    assert response.status_code in (400, 422)
    assert canary not in response.text
    assert "traceback" not in response.text.lower()
    assert "exception" not in response.text.lower()

    made = create(tag="errorcase")
    unknown = client.get("/bookings/no-such-booking-48", headers=headers("member-48"))
    someone_elses = client.get(
        f"/bookings/{made['booking_id']}", headers=headers("different-member")
    )
    assert unknown.status_code == someone_elses.status_code == 404
    assert unknown.json() == someone_elses.json()
    assert made["email"] not in someone_elses.text
    assert made["phone"] not in someone_elses.text

    missing_header = client.get(f"/bookings/{made['booking_id']}")
    assert missing_header.status_code in (400, 401, 422)
    assert made["email"] not in missing_header.text
