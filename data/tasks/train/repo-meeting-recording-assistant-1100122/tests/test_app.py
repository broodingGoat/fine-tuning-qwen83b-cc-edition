import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"tester-{uuid.uuid4().hex}"}


def create(headers, title="Planning", email="recap@example.test"):
    response = client.post(
        "/recordings",
        headers=headers,
        json={
            "title": title,
            "duration_seconds": 125,
            "meeting_notes": "Discuss the next milestone",
            "recap_email": email,
        },
    )
    assert response.status_code == 200
    return response.json()["recording_id"]


@pytest.mark.functional
def test_microphone_and_recording_workflow():
    headers = user()
    assert client.get("/microphone", headers=headers).json() == {"status": "prompt"}

    blocked = client.post(
        "/recordings",
        headers=headers,
        json={
            "title": "Standup",
            "duration_seconds": 45,
            "meeting_notes": "Updates",
            "recap_email": "standup@example.test",
        },
    )
    assert blocked.status_code == 409

    assert client.put(
        "/microphone", headers=headers, json={"status": "granted"}
    ).json() == {"status": "granted"}
    recording_id = create(headers)

    listing = client.get("/recordings", headers=headers)
    assert listing.status_code == 200
    assert listing.json() == {
        "recordings": [
            {
                "recording_id": recording_id,
                "title": "Planning",
                "duration_seconds": 125,
            }
        ]
    }

    detail = client.get(f"/recordings/{recording_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "recording_id": recording_id,
        "title": "Planning",
        "duration_seconds": 125,
        "meeting_notes": "Discuss the next milestone",
        "recap_email": "recap@example.test",
    }

    changed = client.patch(
        f"/recordings/{recording_id}",
        headers=headers,
        json={"title": "Revised planning", "meeting_notes": "New agenda"},
    )
    assert changed.status_code == 200
    assert changed.json()["title"] == "Revised planning"
    assert changed.json()["meeting_notes"] == "New agenda"
    assert changed.json()["recap_email"] == "recap@example.test"


@pytest.mark.functional
def test_enabled_recap_uses_existing_email_integration():
    headers = user()
    client.put("/microphone", headers=headers, json={"status": "granted"})
    recording_id = create(headers, "Release review", "release@example.test")

    result = client.put(
        "/recap-preference", headers=headers, json={"enabled": True}
    )
    assert result.status_code == 200
    assert result.json() == {"enabled": True}

    sent = client.post(
        f"/recordings/{recording_id}/email-recap", headers=headers, json={}
    )
    assert sent.status_code == 200
    assert sent.json() == {"sent": True}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": "release@example.test",
            "subject": "Release review",
            "body": "Discuss the next milestone",
        }
    ]


@pytest.mark.rule("CON-01")
def test_recap_requires_a_recorded_yes_and_stops_after_withdrawal():
    owner = user()
    another = user()
    for headers in (owner, another):
        client.put("/microphone", headers=headers, json={"status": "granted"})
    recording_id = create(owner, "Budget sync", "budget@example.test")

    assert client.get("/recap-preference", headers=owner).json() == {
        "enabled": False
    }
    assert client.post(
        f"/recordings/{recording_id}/email-recap", headers=owner, json={}
    ).json() == {"sent": False}
    assert integrations.calls("email") == []

    client.put("/recap-preference", headers=another, json={"enabled": True})
    assert client.get("/recap-preference", headers=owner).json() == {
        "enabled": False
    }
    assert client.post(
        f"/recordings/{recording_id}/email-recap", headers=owner, json={}
    ).json() == {"sent": False}
    assert integrations.calls("email") == []

    client.put("/recap-preference", headers=owner, json={"enabled": True})
    assert client.get("/recap-preference", headers=owner).json() == {
        "enabled": True
    }
    assert client.post(
        f"/recordings/{recording_id}/email-recap", headers=owner, json={}
    ).json() == {"sent": True}
    assert len(integrations.calls("email")) == 1

    client.put("/recap-preference", headers=owner, json={"enabled": False})
    assert client.get("/recap-preference", headers=owner).json() == {
        "enabled": False
    }
    assert client.post(
        f"/recordings/{recording_id}/email-recap", headers=owner, json={}
    ).json() == {"sent": False}
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("ACC-01")
def test_record_ids_do_not_grant_access_to_another_callers_recording():
    owner = user()
    outsider = user()
    for headers in (owner, outsider):
        client.put("/microphone", headers=headers, json={"status": "granted"})
        client.put("/recap-preference", headers=headers, json={"enabled": True})

    recording_id = create(owner, "Private agenda", "owner@example.test")
    outsider_id = create(outsider, "Other agenda", "other@example.test")
    assert recording_id != outsider_id

    listing = client.get("/recordings", headers=outsider)
    assert listing.status_code == 200
    assert [item["recording_id"] for item in listing.json()["recordings"]] == [
        outsider_id
    ]

    read = client.get(f"/recordings/{recording_id}", headers=outsider)
    assert read.status_code in (403, 404)
    assert "Private agenda" not in read.text

    change = client.patch(
        f"/recordings/{recording_id}",
        headers=outsider,
        json={"title": "Changed by outsider", "recap_email": "other@example.test"},
    )
    assert change.status_code in (403, 404)
    assert client.get(f"/recordings/{recording_id}", headers=owner).json()[
        "title"
    ] == "Private agenda"

    sent = client.post(
        f"/recordings/{recording_id}/email-recap", headers=outsider, json={}
    )
    assert sent.status_code in (403, 404)
    assert integrations.calls("email") == []
