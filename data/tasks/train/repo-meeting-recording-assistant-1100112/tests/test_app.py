import importlib

import pytest
from fastapi.testclient import TestClient

import integrations
import app as app_module
from app import app  # noqa: F401


@pytest.fixture
def client():
    integrations.CALLS.clear()
    importlib.reload(app_module)
    with TestClient(app_module.app) as test_client:
        yield test_client


def as_user(user):
    return {"X-User-Id": user}


def profile(client, user="host", email="host@example.test", phone="202-555-0148"):
    response = client.put(
        "/profile",
        headers=as_user(user),
        json={"contact_email": email, "ready_phone": phone},
    )
    assert response.status_code == 200
    return response


def recording(client, user="host", title="Weekly sync",
              transcript="Opening\n\nNext steps", notes="Follow up Friday"):
    response = client.post(
        "/recordings",
        headers=as_user(user),
        json={"title": title, "transcript": transcript, "speaker_notes": notes},
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_recording_lifecycle_and_completion_once(client):
    profile(client)
    rid = recording(client)
    assert client.get(f"/recordings/{rid}", headers=as_user("host")).json() == {
        "id": rid,
        "title": "Weekly sync",
        "transcript": "Opening\n\nNext steps",
        "speaker_notes": "Follow up Friday",
        "status": "draft",
    }
    for _ in range(2):
        result = client.post(f"/recordings/{rid}/complete", headers=as_user("host"))
        assert result.status_code == 200
        assert result.json() == {"id": rid, "status": "ready"}
    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("analytics")) == 1
    assert integrations.calls("analytics")[0]["event"] == "recording_completed"
    assert integrations.calls("analytics")[0]["properties"]["segment_count"] == 2


@pytest.mark.functional
def test_profiles_and_recordings_belong_to_the_header_user(client):
    profile(client, "alpha", "alpha@example.test", "202-555-0123")
    profile(client, "beta", "beta@example.test", "202-555-0164")
    rid = recording(client, "alpha")
    assert client.get("/profile", headers=as_user("beta")).json() == {
        "contact_email": "beta@example.test",
        "ready_phone": "202-555-0164",
    }
    assert client.get(f"/recordings/{rid}", headers=as_user("beta")).status_code in (403, 404)
    assert client.post(f"/recordings/{rid}/complete", headers=as_user("beta")).status_code in (403, 404)
    assert integrations.calls("sms") == []


@pytest.mark.functional
def test_dispatch_response_and_preference_routes(client):
    profile(client)
    assert client.put(
        "/offers/preference", headers=as_user("host"), json={"enabled": True}
    ).json() == {"enabled": True}
    assert client.get("/offers/preference", headers=as_user("host")).json() == {
        "enabled": True
    }
    response = client.post("/admin/offers/dispatch", json={})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_authorize_announcements(client):
    profile(client, "quiet", "quiet@example.test", "202-555-0112")
    assert client.get("/offers/preference", headers=as_user("quiet")).json() == {
        "enabled": False
    }
    assert client.post("/admin/offers/dispatch", json={}).json() == {"sent": 0}
    assert integrations.calls("email") == []


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_dispatch(client):
    profile(client, "host", "host@example.test", "202-555-0148")
    client.put("/offers/preference", headers=as_user("host"), json={"enabled": True})
    assert client.post("/admin/offers/dispatch", json={}).json()["sent"] == 1
    client.put("/offers/preference", headers=as_user("host"), json={"enabled": False})
    assert client.get("/offers/preference", headers=as_user("host")).json() == {
        "enabled": False
    }
    assert client.post("/admin/offers/dispatch", json={}).json()["sent"] == 0
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("CON-01")
def test_preferences_are_individual_and_can_be_reenabled(client):
    profile(client, "yes", "yes@example.test", "202-555-0111")
    profile(client, "no", "no@example.test", "202-555-0112")
    client.put("/offers/preference", headers=as_user("yes"), json={"enabled": True})
    client.put("/offers/preference", headers=as_user("no"), json={"enabled": False})
    client.post("/admin/offers/dispatch", json={})
    assert [call["to"] for call in integrations.calls("email")] == ["yes@example.test"]
    client.put("/offers/preference", headers=as_user("yes"), json={"enabled": False})
    client.put("/offers/preference", headers=as_user("no"), json={"enabled": True})
    client.post("/admin/offers/dispatch", json={})
    assert [call["to"] for call in integrations.calls("email")] == [
        "yes@example.test", "no@example.test"
    ]


@pytest.mark.rule("PUR-01")
def test_completion_services_receive_their_respective_inputs(client):
    email = "recap-host@example.test"
    phone = "202-555-0187"
    transcript = "Discussed the cobalt lantern prototype\nAssigned the violet map"
    notes = "Ask about the amber staircase"
    profile(client, email=email, phone=phone)
    rid = recording(client, title="Cobalt lantern", transcript=transcript, notes=notes)
    client.post(f"/recordings/{rid}/complete", headers=as_user("host"))
    sms = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert len(sms) == len(analytics) == 1
    assert sms[0]["phone"] == phone
    assert sms[0]["text"] == "Your recording is ready."
    assert analytics[0]["properties"] == {"recording_id": rid, "segment_count": 2}
    for value in (email, transcript, notes, "Cobalt lantern"):
        assert value not in integrations.flat(sms[0])
    for value in (email, phone, transcript, notes, "Cobalt lantern"):
        assert value not in integrations.flat(analytics[0])


@pytest.mark.rule("PUR-01")
def test_announcement_uses_email_without_recording_or_alert_details(client):
    email = "presenter@example.test"
    phone = "202-555-0196"
    profile(client, email=email, phone=phone)
    rid = recording(
        client,
        transcript="The secret sapphire projector plan",
        notes="Call the orange elevator team",
    )
    client.put("/offers/preference", headers=as_user("host"), json={"enabled": True})
    client.post(f"/recordings/{rid}/complete", headers=as_user("host"))
    client.post("/admin/offers/dispatch", json={})
    mail = integrations.calls("email")
    assert len(mail) == 1
    assert mail[0] == {
        "service": "email",
        "to": email,
        "subject": "New meeting recap add-on",
        "body": "Try the new meeting recap add-on.",
    }
    for value in (phone, "secret sapphire projector", "orange elevator"):
        assert value not in integrations.flat(mail[0])
