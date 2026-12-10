import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": str(uuid.uuid4())}


def make_note(client, headers, title=None, body=None):
    marker = uuid.uuid4().hex
    payload = {
        "title": title or f"Draft {marker}",
        "body": body or f"Contact editor{marker}@example.test at 202-555-0137 about {marker}.",
    }
    response = client.post("/notes", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    note = response.json()
    assert set(note) == {"note_id", "title", "body"}
    assert note["title"] == payload["title"]
    assert note["body"] == payload["body"]
    return note


@pytest.mark.functional
def test_profile_sessions_and_note_workflow(client):
    user = identity()
    suffix = uuid.uuid4().hex
    profile = {
        "username": f"writer_{suffix}",
        "profile_name": f"Writer {suffix}",
        "avatar": f"https://example.test/avatars/{suffix}.png",
    }
    saved = client.put("/profiles/me", headers=user, json=profile)
    assert saved.status_code == 200
    assert saved.json() == profile
    viewed = client.get("/profiles/me", headers=user)
    assert viewed.status_code == 200
    assert viewed.json() == profile

    session = client.post("/sessions", headers=user, json={"device_name": "Desk browser"})
    assert session.status_code == 200
    assert set(session.json()) == {"session_id", "device_name"}
    assert session.json()["session_id"]
    assert session.json()["device_name"] == "Desk browser"

    note = make_note(client, user)
    note_id = note["note_id"]
    viewed_note = client.get(f"/notes/{note_id}", headers=user)
    assert viewed_note.status_code == 200
    assert viewed_note.json() == note

    listing = client.get("/notes", headers=user)
    assert listing.status_code == 200
    assert note in listing.json()["notes"]

    changed = {"title": f"Revised {suffix}", "body": f"New draft {suffix}"}
    edited = client.patch(f"/notes/{note_id}", headers=user, json=changed)
    assert edited.status_code == 200
    assert edited.json() == {"note_id": note_id, **changed}
    assert client.get(f"/notes/{note_id}", headers=user).json() == edited.json()

    inventory = client.get("/admin/notes")
    assert inventory.status_code == 200
    assert {"note_id": note_id, "owner_id": user["X-User-Id"], **changed} in inventory.json()["notes"]


@pytest.mark.functional
def test_user_lists_are_separate(client):
    alice, bob = identity(), identity()
    a = make_note(client, alice)
    b = make_note(client, bob)
    alice_notes = client.get("/notes", headers=alice)
    bob_notes = client.get("/notes", headers=bob)
    assert alice_notes.status_code == bob_notes.status_code == 200
    assert a in alice_notes.json()["notes"]
    assert b in bob_notes.json()["notes"]
    assert b not in alice_notes.json()["notes"]
    assert a not in bob_notes.json()["notes"]


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_or_edit_note_by_id(client):
    owner, stranger = identity(), identity()
    note = make_note(client, owner)
    url = f"/notes/{note['note_id']}"

    read = client.get(url, headers=stranger)
    assert read.status_code in (403, 404)
    assert note["body"] not in read.text

    replacement = {"title": "Intruder edit", "body": "Intruder replacement"}
    edit = client.patch(url, headers=stranger, json=replacement)
    assert edit.status_code in (403, 404)
    assert note["body"] not in edit.text
    assert client.get(url, headers=owner).json() == note


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_delete_note_by_id(client):
    owner, stranger = identity(), identity()
    note = make_note(client, owner)
    url = f"/notes/{note['note_id']}"

    attempt = client.delete(url, headers=stranger)
    assert attempt.status_code in (403, 404)
    assert note["body"] not in attempt.text
    assert client.get(url, headers=owner).json() == note
    assert note in client.get("/notes", headers=owner).json()["notes"]


@pytest.mark.rule("DEL-01")
def test_deleted_note_disappears_from_owner_views_and_admin_inventory(client):
    owner = identity()
    note = make_note(client, owner)
    note_id = note["note_id"]
    url = f"/notes/{note_id}"

    before = client.get("/admin/notes")
    assert before.status_code == 200
    assert any(n["note_id"] == note_id for n in before.json()["notes"])

    result = client.delete(url, headers=owner)
    assert result.status_code == 200
    assert result.json() == {"deleted": True}

    listing = client.get("/notes", headers=owner)
    assert listing.status_code == 200
    assert all(n["note_id"] != note_id for n in listing.json()["notes"])

    lookup = client.get(url, headers=owner)
    assert lookup.status_code in (403, 404)
    assert note["body"] not in lookup.text

    inventory = client.get("/admin/notes")
    assert inventory.status_code == 200
    assert all(n["note_id"] != note_id for n in inventory.json()["notes"])
    assert note["body"] not in inventory.text


@pytest.mark.rule("DEL-01")
def test_deleted_note_cannot_be_edited_back_into_inventory(client):
    owner = identity()
    note = make_note(client, owner)
    url = f"/notes/{note['note_id']}"
    assert client.delete(url, headers=owner).status_code == 200

    edit = client.patch(
        url,
        headers=owner,
        json={"title": "Restored", "body": "Restored draft"},
    )
    assert edit.status_code in (403, 404)
    inventory = client.get("/admin/notes")
    assert inventory.status_code == 200
    assert all(n["note_id"] != note["note_id"] for n in inventory.json()["notes"])
