import json
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"writer-{uuid.uuid4().hex}"}


def create(headers, title="Weekend plans", body="Call 202-555-0142"):
    response = client.post(
        "/notes", headers=headers, json={"title": title, "body": body}
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_note_edit_and_history():
    headers = user()
    note_id = create(headers)
    detail = client.get(f"/notes/{note_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": note_id,
        "title": "Weekend plans",
        "body": "Call 202-555-0142",
        "revision": 1,
    }

    edited = client.patch(
        f"/notes/{note_id}",
        headers=headers,
        json={"title": "Revised plans", "body": "Meet at the station"},
    )
    assert edited.status_code == 200
    assert edited.json() == {
        "id": note_id,
        "title": "Revised plans",
        "body": "Meet at the station",
        "revision": 2,
    }
    history = client.get(f"/notes/{note_id}/history", headers=headers)
    assert history.status_code == 200
    assert history.json() == {
        "revisions": [
            {"revision": 1, "title": "Weekend plans", "body": "Call 202-555-0142"},
            {"revision": 2, "title": "Revised plans", "body": "Meet at the station"},
        ]
    }


@pytest.mark.functional
def test_image_attachment():
    headers = user()
    note_id = create(headers)
    added = client.post(
        f"/notes/{note_id}/images",
        headers=headers,
        json={"caption": "Map sketch", "image_data": "ZmFrZS1pbWFnZS0x"},
    )
    assert added.status_code == 200
    image_id = added.json()["image_id"]
    assert added.json() == {"image_id": image_id, "caption": "Map sketch"}
    image = client.get(f"/notes/{note_id}/images/{image_id}", headers=headers)
    assert image.status_code == 200
    assert image.json() == {
        "image_id": image_id,
        "caption": "Map sketch",
        "image_data": "ZmFrZS1pbWFnZS0x",
    }


@pytest.mark.functional
def test_missing_header_and_resource():
    assert client.get("/notes").status_code in (400, 401, 403, 422)
    headers = user()
    assert client.get("/notes/999999999", headers=headers).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_writer_cannot_use_note_id_on_any_note_route():
    owner = user()
    stranger = user()
    marker = f"draft-{uuid.uuid4().hex}@example.test"
    note_id = create(owner, "My draft", marker)
    client.patch(
        f"/notes/{note_id}",
        headers=owner,
        json={"title": "Second draft", "body": marker + " revised"},
    )
    added = client.post(
        f"/notes/{note_id}/images",
        headers=owner,
        json={"caption": "Private sketch", "image_data": "c2tldGNoLWJ5dGVz"},
    )
    assert added.status_code == 200
    image_id = added.json()["image_id"]

    requests = [
        client.get(f"/notes/{note_id}", headers=stranger),
        client.get(f"/notes/{note_id}/history", headers=stranger),
        client.get(f"/notes/{note_id}/images", headers=stranger),
        client.get(f"/notes/{note_id}/images/{image_id}", headers=stranger),
        client.patch(
            f"/notes/{note_id}",
            headers=stranger,
            json={"title": "Changed by stranger", "body": "Changed"},
        ),
        client.post(
            f"/notes/{note_id}/images",
            headers=stranger,
            json={"caption": "Stranger's image", "image_data": "Ynl0ZXM="},
        ),
    ]
    for response in requests:
        assert response.status_code in (403, 404)
        assert marker not in response.text
        assert "Private sketch" not in response.text

    own_note = client.get(f"/notes/{note_id}", headers=owner)
    assert own_note.status_code == 200
    assert own_note.json()["title"] == "Second draft"
    images = client.get(f"/notes/{note_id}/images", headers=owner)
    assert images.status_code == 200
    assert len(images.json()["images"]) == 1
    assert note_id not in [card["id"] for card in client.get("/notes", headers=stranger).json()["notes"]]


@pytest.mark.rule("MIN-01")
def test_list_screens_and_create_receipt_have_their_own_fields():
    headers = user()
    body = f"Remember 203-555-0177 {uuid.uuid4().hex}@example.test"
    created = client.post(
        "/notes", headers=headers, json={"title": "Travel checklist", "body": body}
    )
    assert created.status_code == 200
    assert set(created.json()) == {"id", "title", "revision"}
    note_id = created.json()["id"]

    previous_body = f"Old itinerary {uuid.uuid4().hex}@example.test"
    edited = client.patch(
        f"/notes/{note_id}",
        headers=headers,
        json={"title": "Travel checklist", "body": previous_body},
    )
    assert edited.status_code == 200

    image_data = "cGVyc29uYWwtcGhvdG8tYnl0ZXM="
    uploaded = client.post(
        f"/notes/{note_id}/images",
        headers=headers,
        json={"caption": "Platform photo", "image_data": image_data},
    )
    assert uploaded.status_code == 200
    assert set(uploaded.json()) == {"image_id", "caption"}

    listing = client.get("/notes", headers=headers)
    assert listing.status_code == 200
    cards = listing.json()["notes"]
    card = next(card for card in cards if card["id"] == note_id)
    assert set(card) == {"id", "title", "revision"}
    assert card["revision"] == 2
    assert body not in json.dumps(listing.json())
    assert previous_body not in json.dumps(listing.json())
    assert image_data not in json.dumps(listing.json())

    attachments = client.get(f"/notes/{note_id}/images", headers=headers)
    assert attachments.status_code == 200
    assert attachments.json() == {
        "images": [{"image_id": uploaded.json()["image_id"], "caption": "Platform photo"}]
    }
    assert image_data not in json.dumps(attachments.json())
