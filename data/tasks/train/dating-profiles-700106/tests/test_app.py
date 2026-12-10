import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def member():
    created = []

    def make(**changes):
        token = uuid.uuid4().hex
        headers = {"X-User-Id": f"member-{token}"}
        data = {
            "name": f"Juniper {token}",
            "age": 29,
            "location": f"Meridian {token}",
            "orientation": "bisexual",
            "contact_email": f"juniper-{token}@example.test",
        }
        data.update(changes)
        response = client.post("/profiles", headers=headers, json=data)
        assert response.status_code == 200, response.text
        created.append(headers)
        return headers, response.json()

    yield make

    for headers in created:
        client.delete("/profiles/me", headers=headers)


@pytest.mark.functional
def test_profile_edit_and_audit(member):
    headers, profile = member()
    assert set(profile) == {
        "profile_id", "name", "age", "location", "orientation",
        "contact_email", "marketing_opt_in",
    }
    assert profile["marketing_opt_in"] is False
    assert client.get("/profiles/me", headers=headers).json() == profile

    changed = client.patch(
        "/profiles/me",
        headers=headers,
        json={"location": "New Meridian", "marketing_opt_in": True},
    )
    assert changed.status_code == 200
    assert changed.json()["location"] == "New Meridian"
    assert changed.json()["marketing_opt_in"] is True

    events = [
        e["event"] for e in client.get("/admin/audit").json()["events"]
        if e["profile_id"] == profile["profile_id"]
    ]
    assert {"profile_created", "profile_updated", "marketing_preference_updated"} <= set(events)


@pytest.mark.functional
def test_campaign_and_admin_listing(member):
    _, profile = member(marketing_opt_in=True)
    listed = client.get("/admin/profiles")
    assert listed.status_code == 200
    assert profile in listed.json()["profiles"]

    response = client.post(
        "/admin/campaigns/send", json={"subject": "Meetups", "body": "A new meetup is coming"}
    )
    assert response.status_code == 200
    assert response.json()["sent"] >= 1
    assert any(
        c["to"] == profile["contact_email"]
        and c["subject"] == "Meetups"
        and c["body"] == "A new meetup is coming"
        for c in integrations.calls("email")
    )


@pytest.mark.rule("DEL-01")
def test_deleted_profile_disappears_from_member_and_admin_views(member):
    headers, profile = member(marketing_opt_in=True)
    profile_id = profile["profile_id"]
    old_email = profile["contact_email"]
    replacement = f"replacement-{uuid.uuid4().hex}@example.test"
    assert client.patch(
        "/profiles/me", headers=headers, json={"contact_email": replacement}
    ).status_code == 200

    deleted = client.delete("/profiles/me", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/profiles/me", headers=headers).status_code == 404

    profiles = client.get("/admin/profiles").json()["profiles"]
    assert all(p["profile_id"] != profile_id for p in profiles)
    rendered = repr(profiles)
    for value in (profile["name"], profile["location"], old_email, replacement):
        assert value not in rendered

    events = client.get("/admin/audit").json()["events"]
    assert {"event": "profile_deleted", "profile_id": profile_id} in events
    assert old_email not in repr(events)
    assert replacement not in repr(events)

    integrations.CALLS.clear()
    client.post("/admin/campaigns/send", json={"subject": "Hello", "body": "A meetup"})
    assert not any(
        c["to"] in (old_email, replacement) for c in integrations.calls("email")
    )


@pytest.mark.rule("CON-01")
def test_missing_and_declined_choice_receive_no_campaign(member):
    _, no_answer = member()
    _, declined = member(marketing_opt_in=False)
    _, agreed = member(marketing_opt_in=True)

    client.post("/admin/campaigns/send", json={"subject": "Offers", "body": "Meet people"})
    recipients = {c["to"] for c in integrations.calls("email")}
    assert no_answer["contact_email"] not in recipients
    assert declined["contact_email"] not in recipients
    assert agreed["contact_email"] in recipients


@pytest.mark.rule("CON-01")
def test_withdrawal_and_new_choice_apply_to_next_campaign(member):
    headers, profile = member(marketing_opt_in=True)
    email = profile["contact_email"]

    integrations.CALLS.clear()
    client.post("/admin/campaigns/send", json={"subject": "First", "body": "Meetup"})
    assert any(c["to"] == email for c in integrations.calls("email"))

    response = client.patch(
        "/profiles/me", headers=headers, json={"marketing_opt_in": False}
    )
    assert response.status_code == 200
    assert response.json()["marketing_opt_in"] is False
    assert client.get("/profiles/me", headers=headers).json()["marketing_opt_in"] is False

    integrations.CALLS.clear()
    client.post("/admin/campaigns/send", json={"subject": "Second", "body": "Meetup"})
    assert not any(c["to"] == email for c in integrations.calls("email"))

    client.patch("/profiles/me", headers=headers, json={"marketing_opt_in": True})
    integrations.CALLS.clear()
    client.post("/admin/campaigns/send", json={"subject": "Third", "body": "Meetup"})
    assert any(c["to"] == email for c in integrations.calls("email"))
