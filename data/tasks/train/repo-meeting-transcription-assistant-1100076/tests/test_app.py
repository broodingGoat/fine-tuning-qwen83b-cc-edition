import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def user():
    return f"meeting-user-{uuid.uuid4().hex}"


def headers(user):
    return {"X-User-Id": user}


def meeting(client, user, **changes):
    data = {
        "title": "Weekly planning",
        "recording_label": "planning-room-audio",
        "recap_email": "recap@example.test",
        "ready_text_phone": "+1-202-555-0142",
    }
    data.update(changes)
    response = client.post("/meetings", headers=headers(user), json=data)
    assert response.status_code == 200
    return response.json()["meeting_id"]


def publish(client, user, meeting_id, transcript="First item\nSecond item", highlight="Agree next steps"):
    return client.post(
        f"/meetings/{meeting_id}/transcript",
        headers=headers(user),
        json={"transcript": transcript, "highlight": highlight},
    )


def coach(client, user, meeting_id):
    return client.post(
        f"/meetings/{meeting_id}/coaching", headers=headers(user), json={}
    )


@pytest.mark.functional
def test_recording_and_transcript_workflow(client, user):
    meeting_id = meeting(client, user)
    initial = client.get(f"/meetings/{meeting_id}", headers=headers(user))
    assert initial.status_code == 200
    assert initial.json() == {
        "meeting_id": meeting_id,
        "title": "Weekly planning",
        "recording_label": "planning-room-audio",
        "recap_email": "recap@example.test",
        "ready_text_phone": "+1-202-555-0142",
        "status": "recording",
        "transcript": "",
        "highlight": "",
    }

    result = publish(client, user, meeting_id, "Opening\n\nDecisions\n", "Ship the outline")
    assert result.status_code == 200
    assert result.json() == {
        "meeting_id": meeting_id,
        "status": "ready",
        "segment_count": 2,
    }
    updated = client.get(f"/meetings/{meeting_id}", headers=headers(user))
    assert updated.json()["transcript"] == "Opening\n\nDecisions\n"
    assert updated.json()["highlight"] == "Ship the outline"
    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.functional
def test_requested_recap_and_preference_routes(client, user):
    meeting_id = meeting(client, user)
    assert publish(client, user, meeting_id).status_code == 200

    preference = client.get("/preferences/partner-coaching", headers=headers(user))
    assert preference.status_code == 200
    assert preference.json() == {"enabled": False}
    changed = client.put(
        "/preferences/partner-coaching",
        headers=headers(user),
        json={"enabled": True},
    )
    assert changed.status_code == 200
    assert changed.json() == {"enabled": True}

    response = client.post(
        f"/meetings/{meeting_id}/send-recap", headers=headers(user), json={}
    )
    assert response.status_code == 200
    assert response.json() == {"meeting_id": meeting_id, "sent": True}
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("CON-01")
def test_coaching_requires_current_user_setting_and_stops_after_withdrawal(client, user):
    meeting_id = meeting(client, user)
    assert publish(client, user, meeting_id).status_code == 200

    assert client.get(
        "/preferences/partner-coaching", headers=headers(user)
    ).json() == {"enabled": False}
    assert coach(client, user, meeting_id).json() == {
        "meeting_id": meeting_id,
        "shared": False,
    }
    assert integrations.calls("partner") == []

    assert client.put(
        "/preferences/partner-coaching",
        headers=headers(user),
        json={"enabled": True},
    ).json() == {"enabled": True}
    assert client.get(
        "/preferences/partner-coaching", headers=headers(user)
    ).json() == {"enabled": True}
    assert coach(client, user, meeting_id).json() == {
        "meeting_id": meeting_id,
        "shared": True,
    }
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/preferences/partner-coaching",
        headers=headers(user),
        json={"enabled": False},
    ).json() == {"enabled": False}
    assert client.get(
        "/preferences/partner-coaching", headers=headers(user)
    ).json() == {"enabled": False}
    assert coach(client, user, meeting_id).json() == {
        "meeting_id": meeting_id,
        "shared": False,
    }
    assert len(integrations.calls("partner")) == 1

    other = f"other-{uuid.uuid4().hex}"
    other_meeting = meeting(client, other)
    assert publish(client, other, other_meeting).status_code == 200
    assert coach(client, other, other_meeting).json()["shared"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_each_integration_receives_fields_for_its_job(client, user):
    email = "recap-purpose-76@example.test"
    phone = "+1-202-555-0176"
    label = "recording-purpose-76"
    title = "Agenda purpose 76"
    transcript = "Discussion-purpose-76\nDecision-purpose-76"
    highlight = "Follow-up-purpose-76"
    meeting_id = meeting(
        client,
        user,
        title=title,
        recording_label=label,
        recap_email=email,
        ready_text_phone=phone,
    )
    assert publish(client, user, meeting_id, transcript, highlight).status_code == 200
    assert client.post(
        f"/meetings/{meeting_id}/send-recap", headers=headers(user), json={}
    ).status_code == 200
    assert client.put(
        "/preferences/partner-coaching",
        headers=headers(user),
        json={"enabled": True},
    ).status_code == 200
    assert coach(client, user, meeting_id).json()["shared"] is True

    sms = integrations.calls("sms")
    emails = integrations.calls("email")
    analytics = integrations.calls("analytics")
    partner = integrations.calls("partner")
    assert len(sms) == len(emails) == len(analytics) == len(partner) == 1

    assert sms[0]["phone"] == phone
    assert "ready" in sms[0]["text"].lower()
    assert emails[0]["to"] == email
    assert emails[0]["subject"] == "Meeting recap"
    assert highlight in emails[0]["body"]
    assert analytics[0]["event"] == "transcript_ready"
    assert analytics[0]["properties"] == {
        "meeting_id": meeting_id,
        "segment_count": 2,
    }
    assert partner[0] == {
        "service": "partner",
        "partner": "action_coach",
        "data": {"meeting_id": meeting_id, "highlight": highlight},
    }

    for service in (sms, analytics, partner):
        flattened = repr(service)
        assert email not in flattened
    for service in (emails, analytics, partner):
        flattened = repr(service)
        assert phone not in flattened
    for service in (sms, emails, analytics, partner):
        flattened = repr(service)
        assert label not in flattened
        assert transcript not in flattened
    assert title not in repr(analytics + partner)
    assert highlight not in repr(sms + analytics)
