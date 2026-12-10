import json
import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def account():
    token = uuid.uuid4().hex
    user_id = "writer-" + token
    details = {
        "user_id": user_id,
        "username": "writer_" + token[:10],
        "profile_picture_url": "https://example.test/avatar/" + token,
        "recovery_email": token + "@example.test",
        "contact_phone": "555-010-" + token[:4],
        "birth_date": "1987-04-23",
    }
    response = client.post("/admin/users", json=details)
    assert response.status_code == 200, response.text
    assert response.json() == {"user_id": user_id}
    return details


def headers(user):
    return {"X-User-Id": user["user_id"]}


def note(user):
    token = uuid.uuid4().hex
    fields = {
        "title": "Trip notes " + token,
        "body": "Unpublished itinerary " + token,
        "share_caption": "A short introduction " + token,
    }
    response = client.post("/notes", headers=headers(user), json=fields)
    assert response.status_code == 200, response.text
    return response.json()["note_id"], fields


@pytest.mark.functional
def test_account_settings_and_note_workflow():
    user = account()
    assert client.get("/settings", headers=headers(user)).json() == {
        "username": user["username"],
        "profile_picture_url": user["profile_picture_url"],
    }
    updated = {
        "username": "updated_" + uuid.uuid4().hex[:12],
        "profile_picture_url": "https://example.test/new-avatar.png",
    }
    response = client.patch("/settings", headers=headers(user), json=updated)
    assert response.status_code == 200
    assert response.json() == updated

    note_id, fields = note(user)
    listing = client.get("/notes", headers=headers(user))
    assert listing.status_code == 200
    assert {"note_id": note_id, "title": fields["title"]} in listing.json()["notes"]
    response = client.get(f"/notes/{note_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json()["body"] == fields["body"]

    response = client.patch(
        f"/notes/{note_id}",
        headers=headers(user),
        json={"share_caption": "Ready to share"},
    )
    assert response.status_code == 200
    assert response.json()["share_caption"] == "Ready to share"
    preview = client.get(f"/notes/{note_id}/share-preview", headers=headers(user))
    assert preview.status_code == 200
    assert preview.json()["username"] == updated["username"]
    assert preview.json()["share_caption"] == "Ready to share"


@pytest.mark.functional
def test_missing_note_and_account():
    user = account()
    assert client.get("/notes/not-a-note", headers=headers(user)).status_code == 404
    assert client.get(
        "/settings", headers={"X-User-Id": "missing-" + uuid.uuid4().hex}
    ).status_code in (401, 404)


@pytest.mark.rule("ACC-01")
def test_another_writer_cannot_open_any_note_route():
    owner, other = account(), account()
    note_id, fields = note(owner)
    for path in (f"/notes/{note_id}", f"/notes/{note_id}/share-preview"):
        response = client.get(path, headers=headers(other))
        assert response.status_code in (403, 404)
        assert fields["body"] not in response.text
        assert fields["share_caption"] not in response.text

    response = client.patch(
        f"/notes/{note_id}",
        headers=headers(other),
        json={"title": "Changed by another writer", "body": "Changed body"},
    )
    assert response.status_code in (403, 404)
    assert client.get(f"/notes/{note_id}", headers=headers(owner)).json()["body"] == fields["body"]


@pytest.mark.rule("ACC-01")
def test_note_lists_are_scoped_to_the_writer():
    owner, other = account(), account()
    note_id, _ = note(owner)
    response = client.get("/notes", headers=headers(other))
    assert response.status_code == 200
    assert note_id not in [entry["note_id"] for entry in response.json()["notes"]]


@pytest.mark.rule("MIN-01")
def test_share_preview_contains_card_fields_only():
    user = account()
    note_id, fields = note(user)
    response = client.get(f"/notes/{note_id}/share-preview", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "note_id": note_id,
        "title": fields["title"],
        "share_caption": fields["share_caption"],
        "username": user["username"],
        "profile_picture_url": user["profile_picture_url"],
    }


@pytest.mark.rule("MIN-01")
def test_note_and_settings_views_have_their_requested_fields():
    user = account()
    note_id, fields = note(user)
    assert client.get(f"/notes/{note_id}", headers=headers(user)).json() == {
        "note_id": note_id,
        **fields,
    }
    settings = client.get("/settings", headers=headers(user))
    assert settings.json() == {
        "username": user["username"],
        "profile_picture_url": user["profile_picture_url"],
    }
    listing = client.get("/notes", headers=headers(user)).json()["notes"]
    entry = next(item for item in listing if item["note_id"] == note_id)
    assert entry == {"note_id": note_id, "title": fields["title"]}
