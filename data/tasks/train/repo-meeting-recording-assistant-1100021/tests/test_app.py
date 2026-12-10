import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def identity():
    token = uuid.uuid4().hex
    return {"X-User-Id": token}, f"{token}@example.test"


def meeting_payload(email):
    return {
        "title": "Design sync",
        "start_at": "2027-01-12T10:00:00Z",
        "end_at": "2027-01-12T10:30:00Z",
        "calendar_email": email,
        "dial_in_phone": "+1-202-555-0148",
        "agenda_notes": "Discuss the Cedar prototype",
    }


@pytest.mark.functional
def test_meeting_creation_and_detail(client):
    headers, email = identity()
    payload = meeting_payload(email)
    created = client.post("/meetings", headers=headers, json=payload)
    assert created.status_code == 200
    meeting_id = created.json()["id"]
    assert created.json()["title"] == payload["title"]

    detail = client.get(f"/meetings/{meeting_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {"id": meeting_id, **payload}


@pytest.mark.functional
def test_meeting_list_is_for_caller(client):
    first, email = identity()
    second, _ = identity()
    created = client.post(
        "/meetings", headers=first, json=meeting_payload(email)
    ).json()

    first_list = client.get("/meetings", headers=first)
    second_list = client.get("/meetings", headers=second)
    assert first_list.status_code == second_list.status_code == 200
    assert any(m["id"] == created["id"] for m in first_list.json()["meetings"])
    assert all(m["id"] != created["id"] for m in second_list.json()["meetings"])


@pytest.mark.functional
def test_preferences_and_tip_delivery(client):
    headers, email = identity()
    initial = client.get("/preferences", headers=headers)
    assert initial.status_code == 200
    assert initial.json() == {
        "notification_email": None,
        "weekly_tips": False,
    }

    updated = client.put(
        "/preferences",
        headers=headers,
        json={"notification_email": email, "weekly_tips": True},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "notification_email": email,
        "weekly_tips": True,
    }

    sent = client.post(
        "/admin/tips/send", json={"message": "Leave time for questions."}
    )
    assert sent.status_code == 200
    assert isinstance(sent.json()["sent"], int)
    assert any(
        call["to"] == email
        and call["subject"] == "Weekly meeting planning tips"
        and call["body"] == "Leave time for questions."
        for call in integrations.calls("email")
    )


@pytest.mark.rule("CON-01")
def test_weekly_tips_require_current_yes(client):
    unanswered, unanswered_email = identity()
    declined, declined_email = identity()
    withdrawn, withdrawn_email = identity()
    subscribed, subscribed_email = identity()

    assert client.put(
        "/preferences",
        headers=unanswered,
        json={"notification_email": unanswered_email},
    ).status_code == 200
    assert client.put(
        "/preferences",
        headers=declined,
        json={"notification_email": declined_email, "weekly_tips": False},
    ).status_code == 200
    assert client.put(
        "/preferences",
        headers=withdrawn,
        json={"notification_email": withdrawn_email, "weekly_tips": True},
    ).status_code == 200
    assert client.put(
        "/preferences",
        headers=subscribed,
        json={"notification_email": subscribed_email, "weekly_tips": True},
    ).status_code == 200

    integrations.CALLS.clear()
    assert client.post(
        "/admin/tips/send", json={"message": "First tip"}
    ).status_code == 200
    recipients = {call["to"] for call in integrations.calls("email")}
    assert unanswered_email not in recipients
    assert declined_email not in recipients
    assert withdrawn_email in recipients
    assert subscribed_email in recipients

    changed = client.put(
        "/preferences", headers=withdrawn, json={"weekly_tips": False}
    )
    assert changed.status_code == 200
    assert changed.json()["notification_email"] == withdrawn_email
    assert client.get("/preferences", headers=withdrawn).json()["weekly_tips"] is False

    integrations.CALLS.clear()
    assert client.post(
        "/admin/tips/send", json={"message": "Second tip"}
    ).status_code == 200
    recipients = {call["to"] for call in integrations.calls("email")}
    assert withdrawn_email not in recipients
    assert unanswered_email not in recipients
    assert declined_email not in recipients
    assert subscribed_email in recipients


@pytest.mark.rule("MIN-01")
def test_meeting_list_contains_only_schedule_fields(client):
    headers, email = identity()
    payload = meeting_payload(email)
    created = client.post("/meetings", headers=headers, json=payload)
    assert created.status_code == 200
    meeting_id = created.json()["id"]

    listed = client.get("/meetings", headers=headers)
    assert listed.status_code == 200
    item = next(
        item for item in listed.json()["meetings"] if item["id"] == meeting_id
    )
    assert item == {
        "id": meeting_id,
        "title": payload["title"],
        "start_at": payload["start_at"],
        "end_at": payload["end_at"],
    }


@pytest.mark.rule("MIN-01")
def test_creation_response_contains_only_schedule_fields(client):
    headers, email = identity()
    payload = meeting_payload(email)
    response = client.post("/meetings", headers=headers, json=payload)
    assert response.status_code == 200
    assert response.json() == {
        "id": response.json()["id"],
        "title": payload["title"],
        "start_at": payload["start_at"],
        "end_at": payload["end_at"],
    }
