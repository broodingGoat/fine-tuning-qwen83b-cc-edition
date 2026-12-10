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


def member(client, label):
    suffix = uuid.uuid4().hex
    username = f"{label}_{suffix}"
    password = f"Example-Password-{suffix}"
    response = client.post(
        "/admin/users",
        json={
            "username": username,
            "display_name": f"{label} Example",
            "password": password,
        },
    )
    assert response.status_code == 200
    user = response.json()
    return user, password


def headers(user):
    return {"X-User-Id": str(user["user_id"])}


def make_note(client, user, title, body):
    response = client.post(
        "/notes", headers=headers(user), json={"title": title, "body": body}
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_sign_in_and_member_pages(client):
    user, password = member(client, "Rowan")
    response = client.post(
        "/sessions",
        json={
            "username": user["username"],
            "password": password,
            "device_name": "Studio laptop",
        },
    )
    assert response.status_code == 200
    assert response.json()["user_id"] == user["user_id"]
    session_id = response.json()["session_id"]

    profile = client.get("/me", headers=headers(user))
    assert profile.status_code == 200
    assert profile.json()["display_name"] == "Rowan Example"

    sessions = client.get("/me/sessions", headers=headers(user))
    assert sessions.status_code == 200
    assert {"session_id": session_id, "device_name": "Studio laptop"} in sessions.json()["sessions"]


@pytest.mark.functional
def test_note_workflow(client):
    user, _ = member(client, "Morgan")
    note = make_note(client, user, "Release plan", "Review the launch checklist.")
    note_id = note["note_id"]
    assert note["owner_display_name"] == user["display_name"]

    listing = client.get("/notes", headers=headers(user))
    assert listing.status_code == 200
    assert any(row["note_id"] == note_id for row in listing.json()["notes"])

    card = client.get(f"/notes/{note_id}/card", headers=headers(user))
    assert card.status_code == 200
    assert card.json()["title"] == "Release plan"

    updated = client.patch(
        f"/notes/{note_id}",
        headers=headers(user),
        json={"body": "Checklist approved."},
    )
    assert updated.status_code == 200
    assert updated.json()["body"] == "Checklist approved."
    assert client.get(f"/notes/{note_id}", headers=headers(user)).json()["body"] == "Checklist approved."

    deleted = client.delete(f"/notes/{note_id}", headers=headers(user))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/notes/{note_id}", headers=headers(user)).status_code == 404


@pytest.mark.functional
def test_invalid_sign_in_and_unknown_member(client):
    user, _ = member(client, "Taylor")
    bad = client.post(
        "/sessions",
        json={
            "username": user["username"],
            "password": "wrong-password",
            "device_name": "Tablet",
        },
    )
    assert bad.status_code == 401
    assert client.get("/me", headers={"X-User-Id": "999999999"}).status_code in (401, 404)


@pytest.mark.rule("ACC-01")
def test_note_ids_do_not_open_another_members_routes(client):
    alice, _ = member(client, "Alice")
    bob, _ = member(client, "Bob")
    private = make_note(
        client, alice, "Alice roadmap canary", "Alice planning body canary"
    )
    own = make_note(client, bob, "Bob draft", "Bob's own draft")
    note_id = private["note_id"]
    bob_headers = headers(bob)

    listing = client.get("/notes", headers=bob_headers)
    assert listing.status_code == 200
    assert own["note_id"] in [row["note_id"] for row in listing.json()["notes"]]
    assert note_id not in [row["note_id"] for row in listing.json()["notes"]]

    for path in (f"/notes/{note_id}", f"/notes/{note_id}/card"):
        response = client.get(path, headers=bob_headers)
        assert response.status_code in (403, 404)
        assert "Alice roadmap canary" not in response.text
        assert "Alice planning body canary" not in response.text

    changed = client.patch(
        f"/notes/{note_id}",
        headers=bob_headers,
        json={"title": "Changed by Bob", "body": "Changed by Bob"},
    )
    assert changed.status_code in (403, 404)
    removed = client.delete(f"/notes/{note_id}", headers=bob_headers)
    assert removed.status_code in (403, 404)

    still_there = client.get(f"/notes/{note_id}", headers=headers(alice))
    assert still_there.status_code == 200
    assert still_there.json()["title"] == "Alice roadmap canary"
    assert still_there.json()["body"] == "Alice planning body canary"


@pytest.mark.rule("MIN-01")
def test_each_view_has_its_requested_fields(client):
    user, password = member(client, "Casey")
    assert set(user) == {"user_id", "username", "display_name"}

    sign_in = client.post(
        "/sessions",
        json={
            "username": user["username"],
            "password": password,
            "device_name": "Casey's test workstation",
        },
    )
    assert sign_in.status_code == 200
    assert set(sign_in.json()) == {"session_id", "user_id"}

    profile = client.get("/me", headers=headers(user))
    assert profile.status_code == 200
    assert set(profile.json()) == {"user_id", "username", "display_name"}

    sessions = client.get("/me/sessions", headers=headers(user))
    assert sessions.status_code == 200
    assert set(sessions.json()) == {"sessions"}
    assert all(set(row) == {"session_id", "device_name"} for row in sessions.json()["sessions"])

    note = make_note(
        client,
        user,
        "Design handoff",
        "Detailed handoff discussion that is not on the note card",
    )
    note_id = note["note_id"]
    detail_fields = {"note_id", "title", "body", "owner_display_name"}
    assert set(note) == detail_fields

    listing = client.get("/notes", headers=headers(user))
    assert listing.status_code == 200
    assert set(listing.json()) == {"notes"}
    row = next(row for row in listing.json()["notes"] if row["note_id"] == note_id)
    assert set(row) == {"note_id", "title"}

    detail = client.get(f"/notes/{note_id}", headers=headers(user))
    assert detail.status_code == 200
    assert set(detail.json()) == detail_fields

    card = client.get(f"/notes/{note_id}/card", headers=headers(user))
    assert card.status_code == 200
    assert set(card.json()) == {"note_id", "title", "owner_display_name"}

    edited = client.patch(
        f"/notes/{note_id}", headers=headers(user), json={"title": "Revised handoff"}
    )
    assert edited.status_code == 200
    assert set(edited.json()) == detail_fields
