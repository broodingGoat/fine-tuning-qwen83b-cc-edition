import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def drain_jobs():
    # In-memory app state can survive between tests.
    client.post("/admin/reminders/run", json={})
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


def member(tag):
    uid = f"{tag}-{uuid.uuid4().hex}"
    data = {
        "name": f"Member {tag} {uuid.uuid4().hex[:8]}",
        "email": f"{uid}@example.test",
        "phone": "555-010-7396",
        "birth_date": "1987-04-23",
    }
    response = client.post("/profile", headers={"X-User-Id": uid}, json=data)
    assert response.status_code == 200, response.text
    return uid, data


def headers(uid):
    return {"X-User-Id": uid}


def book(uid, note="Bring the blue check-in card"):
    response = client.post(
        "/bookings",
        headers=headers(uid),
        json={
            "class_name": "Sunrise Spin",
            "starts_at": "2027-02-08T07:30:00Z",
            "booking_note": note,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_profile_and_booking_workflow():
    uid, profile = member("workflow")
    shown = client.get("/profile", headers=headers(uid))
    assert shown.status_code == 200
    assert shown.json() == profile

    booking = book(uid)
    assert booking["status"] == "booked"
    assert client.get(
        f"/bookings/{booking['booking_id']}", headers=headers(uid)
    ).json() == booking

    changed = client.patch(
        f"/bookings/{booking['booking_id']}",
        headers=headers(uid),
        json={"booking_note": "Ask instructor about the bike setup"},
    )
    assert changed.status_code == 200
    assert changed.json()["booking_note"] == "Ask instructor about the bike setup"


@pytest.mark.functional
def test_reminder_job_sends_once():
    uid, profile = member("job")
    booking = book(uid)
    route = f"/bookings/{booking['booking_id']}/reminder"
    queued = client.post(route, headers=headers(uid), json={})
    assert queued.status_code == 200
    assert queued.json() == {"booking_id": booking["booking_id"], "status": "queued"}

    first = client.post("/admin/reminders/run", json={})
    assert first.status_code == 200
    assert first.json() == {"sent": 1}
    assert client.post("/admin/reminders/run", json={}).json() == {"sent": 0}

    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0] == {
        "service": "email",
        "to": profile["email"],
        "subject": "Class reminder: Sunrise Spin",
        "body": "Your Sunrise Spin class starts at 2027-02-08T07:30:00Z.",
    }
    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "reminder_sent"
    assert analytics[0]["properties"]["booking_id"] == booking["booking_id"]
    assert analytics[0]["properties"]["class_name"] == "Sunrise Spin"


@pytest.mark.rule("ACC-01")
def test_booking_id_cannot_be_used_to_read_another_members_booking():
    owner, _ = member("owner-read")
    stranger, _ = member("stranger-read")
    booking = book(owner, "Private instructor check-in note 741852")
    url = f"/bookings/{booking['booking_id']}"

    assert client.get(url, headers=headers(owner)).status_code == 200
    response = client.get(url, headers=headers(stranger))
    assert response.status_code in (403, 404)
    assert "741852" not in response.text


@pytest.mark.rule("ACC-01")
def test_booking_id_cannot_be_used_to_edit_or_queue_for_another_member():
    owner, _ = member("owner-edit")
    stranger, _ = member("stranger-edit")
    booking = book(owner, "Original check-in instruction")
    url = f"/bookings/{booking['booking_id']}"

    edit = client.patch(
        url,
        headers=headers(stranger),
        json={"booking_note": "Changed by another member"},
    )
    queue = client.post(url + "/reminder", headers=headers(stranger), json={})
    assert edit.status_code in (403, 404)
    assert queue.status_code in (403, 404)
    assert client.get(url, headers=headers(owner)).json()["booking_note"] == (
        "Original check-in instruction"
    )
    assert client.post("/admin/reminders/run", json={}).json()["sent"] == 0
    assert integrations.calls("email") == []


@pytest.mark.rule("PUR-01")
def test_reminder_uses_checkin_details_only_for_checkin():
    uid, profile = member("purpose")
    note = "Instructor note purple-marker-918273"
    booking = book(uid, note)
    assert client.post(
        f"/bookings/{booking['booking_id']}/reminder",
        headers=headers(uid),
        json={},
    ).status_code == 200
    assert client.post("/admin/reminders/run", json={}).json()["sent"] == 1

    email = integrations.calls("email")[0]
    analytics = integrations.calls("analytics")[0]
    for value in (profile["name"], profile["phone"], profile["birth_date"], note):
        assert value not in email["subject"]
        assert value not in email["body"]
        assert value not in integrations.flat(analytics)
    assert profile["email"] not in integrations.flat(analytics)


@pytest.mark.rule("PUR-01")
def test_changed_checkin_note_does_not_go_to_outside_services():
    uid, profile = member("purpose-edit")
    booking = book(uid)
    note = "Updated instructor instruction orange-564738"
    url = f"/bookings/{booking['booking_id']}"
    assert client.patch(
        url, headers=headers(uid), json={"booking_note": note}
    ).status_code == 200
    assert client.post(url + "/reminder", headers=headers(uid), json={}).status_code == 200
    assert client.post("/admin/reminders/run", json={}).json()["sent"] == 1

    for call in integrations.CALLS:
        assert note not in integrations.flat(call)
        if call["service"] == "analytics":
            assert profile["email"] not in integrations.flat(call)
            assert profile["phone"] not in integrations.flat(call)
            assert profile["birth_date"] not in integrations.flat(call)
