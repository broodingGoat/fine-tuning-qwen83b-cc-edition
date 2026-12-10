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


def identity():
    return {"X-User-Id": "acct-" + uuid.uuid4().hex}


def profile(client, headers, name, email):
    response = client.put(
        "/profile",
        headers=headers,
        json={"display_name": name, "email": email},
    )
    assert response.status_code == 200
    return response.json()


def note(client, headers, title, text, attachment):
    response = client.post(
        "/notes",
        headers=headers,
        json={
            "title": title,
            "text": text,
            "attachment_name": title + ".txt",
            "attachment_content": attachment,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_read_and_email_a_note(client):
    user = identity()
    email = "writer-" + uuid.uuid4().hex + "@example.test"
    saved_profile = profile(client, user, "Example Writer", email)
    assert saved_profile == {
        "user_id": user["X-User-Id"],
        "display_name": "Example Writer",
        "email": email,
    }

    created = note(client, user, "Weekend draft", "First paragraph.", "Sketch text.")
    assert isinstance(created["id"], int)
    assert client.get(f"/notes/{created['id']}", headers=user).json() == created

    sent = client.post(f"/notes/{created['id']}/email", headers=user, json={})
    assert sent.status_code == 200
    assert sent.json() == {"sent": True, "note_id": created["id"]}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": email,
        "subject": "Your note: Weekend draft",
        "body": "First paragraph.\n\nAttachment: Weekend draft.txt\nSketch text.",
    }]


@pytest.mark.functional
def test_archive_before_any_delivery(client):
    user = identity()
    email = "archive-" + uuid.uuid4().hex + "@example.test"
    saved_profile = profile(client, user, "Archive Writer", email)
    first = note(client, user, "A draft", "Draft words", "Clipping contents")
    second = note(client, user, "Another draft", "More words", "Another clipping")
    archive = client.get("/me/data", headers=user)
    assert archive.status_code == 200
    assert archive.json() == {
        "profile": saved_profile,
        "notes": [first, second],
        "deliveries": [],
    }


@pytest.mark.rule("ACC-01")
def test_note_ids_cannot_cross_accounts_on_read_or_email(client):
    owner, stranger = identity(), identity()
    owner_email = "owner-" + uuid.uuid4().hex + "@example.test"
    stranger_email = "other-" + uuid.uuid4().hex + "@example.test"
    profile(client, owner, "Owner", owner_email)
    profile(client, stranger, "Other", stranger_email)
    owned = note(client, owner, "Owner's draft", "Owner's lines", "Owner's attachment")
    theirs = note(client, stranger, "Other draft", "Other lines", "Other attachment")

    assert owned["id"] != theirs["id"]
    denied_read = client.get(f"/notes/{owned['id']}", headers=stranger)
    assert denied_read.status_code in (403, 404)
    assert "Owner's lines" not in denied_read.text
    denied_email = client.post(f"/notes/{owned['id']}/email", headers=stranger, json={})
    assert denied_email.status_code in (403, 404)
    assert integrations.calls("email") == []

    assert client.get(f"/notes/{theirs['id']}", headers=owner).status_code in (403, 404)
    owner_archive = client.get("/me/data", headers=owner).json()
    stranger_archive = client.get("/me/data", headers=stranger).json()
    assert owner_archive["notes"] == [owned]
    assert stranger_archive["notes"] == [theirs]
    assert client.get(f"/notes/{owned['id']}", headers=owner).json() == owned


@pytest.mark.rule("TRN-01")
def test_archive_includes_contents_and_actual_delivery_history(client):
    user = identity()
    old_email = "first-" + uuid.uuid4().hex + "@example.test"
    new_email = "second-" + uuid.uuid4().hex + "@example.test"
    profile(client, user, "Note Maker", old_email)
    first = note(client, user, "Ideas", "Unsent idea text", "Unsent attachment text")
    second = note(client, user, "Itinerary", "Route details", "Ticket clipping")
    assert client.post(f"/notes/{second['id']}/email", headers=user, json={}).status_code == 200
    updated_profile = profile(client, user, "Note Maker", new_email)
    assert client.post(f"/notes/{second['id']}/email", headers=user, json={}).status_code == 200

    archive_response = client.get("/me/data", headers=user)
    assert archive_response.status_code == 200
    archive = archive_response.json()
    assert archive["profile"] == updated_profile
    assert archive["notes"] == [first, second]
    assert len(integrations.calls("email")) == 2
    assert archive["deliveries"] == [
        {
            "note_id": second["id"],
            "service": "email",
            "to": call["to"],
            "subject": call["subject"],
            "body": call["body"],
        }
        for call in integrations.calls("email")
    ]
    assert [item["to"] for item in archive["deliveries"]] == [old_email, new_email]
