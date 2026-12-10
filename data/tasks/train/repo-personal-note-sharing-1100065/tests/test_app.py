import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return f"writer-{uuid.uuid4().hex}"


def headers(identity):
    return {"X-User-Id": identity}


def create(owner, *, title="Draft", content="A note", tags=None):
    response = client.post(
        "/notes",
        headers=headers(owner),
        json={"title": title, "content": content, "tags": tags or ["ideas"]},
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_author_can_create_list_read_and_edit():
    author = user()
    note_id = create(author, title="Weekend plan", content="Meet at noon", tags=["plans"])
    listing = client.get("/notes", headers=headers(author))
    assert listing.status_code == 200
    assert any(n["id"] == note_id and n["title"] == "Weekend plan"
               for n in listing.json()["notes"])

    detail = client.get(f"/notes/{note_id}", headers=headers(author))
    assert detail.status_code == 200
    assert detail.json()["content"] == "Meet at noon"
    assert detail.json()["owner_id"] == author

    updated = client.patch(
        f"/notes/{note_id}", headers=headers(author),
        json={"content": "Meet at one", "tags": ["revised"]},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Weekend plan"
    assert updated.json()["content"] == "Meet at one"
    assert updated.json()["tags"] == ["revised"]


@pytest.mark.functional
def test_sharing_gives_recipient_a_readable_note():
    author, recipient = user(), user()
    note_id = create(author, title="Recipe", content="Simmer for ten minutes")
    shared = client.post(
        f"/notes/{note_id}/shares", headers=headers(author),
        json={"recipient_id": recipient},
    )
    assert shared.status_code == 200
    assert shared.json() == {"note_id": note_id, "recipient_id": recipient}

    recipients = client.get(f"/notes/{note_id}/shares", headers=headers(author))
    assert recipients.status_code == 200
    assert recipient in recipients.json()["recipient_ids"]

    inbox = client.get("/shared", headers=headers(recipient))
    assert inbox.status_code == 200
    assert any(n["id"] == note_id and n["owner_id"] == author
               for n in inbox.json()["notes"])
    detail = client.get(f"/notes/{note_id}", headers=headers(recipient))
    assert detail.status_code == 200
    assert detail.json()["content"] == "Simmer for ten minutes"


@pytest.mark.rule("ACC-01")
def test_unshared_note_id_cannot_be_used_by_another_account():
    author, stranger, target = user(), user(), user()
    private_text = "The copper lantern is behind the sofa"
    note_id = create(author, content=private_text)
    path = f"/notes/{note_id}"

    for response in (
        client.get(path, headers=headers(stranger)),
        client.patch(path, headers=headers(stranger), json={"title": "Taken"}),
        client.post(f"{path}/shares", headers=headers(stranger),
                    json={"recipient_id": target}),
        client.get(f"{path}/shares", headers=headers(stranger)),
    ):
        assert response.status_code in (401, 403, 404)
        assert private_text not in response.text

    own = client.get("/notes", headers=headers(stranger))
    shared = client.get("/shared", headers=headers(stranger))
    assert own.status_code == shared.status_code == 200
    assert all(n["id"] != note_id for n in own.json()["notes"])
    assert all(n["id"] != note_id for n in shared.json()["notes"])
    assert client.get(path, headers=headers(author)).json()["title"] == "Draft"
    assert client.get(path, headers=headers(target)).status_code in (401, 403, 404)


@pytest.mark.rule("ACC-01")
def test_shared_read_access_does_not_grant_author_actions():
    author, recipient, other = user(), user(), user()
    note_id = create(author, content="Original wording")
    path = f"/notes/{note_id}"
    assert client.post(
        f"{path}/shares", headers=headers(author), json={"recipient_id": recipient}
    ).status_code == 200

    assert client.get(path, headers=headers(recipient)).status_code == 200
    for response in (
        client.patch(path, headers=headers(recipient),
                     json={"content": "Changed wording"}),
        client.post(f"{path}/shares", headers=headers(recipient),
                    json={"recipient_id": other}),
        client.get(f"{path}/shares", headers=headers(recipient)),
    ):
        assert response.status_code in (401, 403, 404)
    assert client.get(path, headers=headers(author)).json()["content"] == "Original wording"
    assert client.get(path, headers=headers(other)).status_code in (401, 403, 404)


@pytest.mark.rule("MIN-01")
def test_note_lists_are_summaries_not_full_notes():
    author, recipient = user(), user()
    full_text = "Bring the violet notebook and the long handwritten itinerary"
    note_id = create(author, title="Trip outline", content=full_text,
                     tags=["travel", "draft"])
    assert client.post(
        f"/notes/{note_id}/shares", headers=headers(author),
        json={"recipient_id": recipient},
    ).status_code == 200

    own = next(n for n in client.get(
        "/notes", headers=headers(author)).json()["notes"] if n["id"] == note_id)
    received = next(n for n in client.get(
        "/shared", headers=headers(recipient)).json()["notes"] if n["id"] == note_id)
    assert set(own) == {"id", "title", "tags"}
    assert set(received) == {"id", "title", "tags", "owner_id"}
    assert own["title"] == received["title"] == "Trip outline"
    assert own["tags"] == received["tags"] == ["travel", "draft"]
    assert full_text not in repr(own)
    assert full_text not in repr(received)


@pytest.mark.rule("MIN-01")
def test_create_and_share_receipts_have_their_documented_fields():
    author, recipient = user(), user()
    created = client.post(
        "/notes", headers=headers(author),
        json={"title": "Sketch", "content": "Unpublished paragraph", "tags": []},
    )
    assert created.status_code == 200
    assert set(created.json()) == {"id", "title", "tags"}
    shared = client.post(
        f"/notes/{created.json()['id']}/shares",
        headers=headers(author), json={"recipient_id": recipient},
    )
    assert shared.status_code == 200
    assert set(shared.json()) == {"note_id", "recipient_id"}
