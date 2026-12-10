import base64
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def user():
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def make_note(client, headers):
    response = client.post(
        "/notes",
        headers=headers,
        json={"title": "Weekend walk", "body": "Meet beside the old clock."},
    )
    assert response.status_code == 200
    return response.json()["note_id"]


def make_photo(client, headers, note_id, caption="Clock tower"):
    image = base64.b64encode(b"fake photo bytes").decode()
    response = client.post(
        f"/notes/{note_id}/attachments",
        headers=headers,
        json={
            "filename": "walk-photo.jpg",
            "caption": caption,
            "image_base64": image,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_photo_gallery_edit_and_export(client):
    headers = user()
    note_id = make_note(client, headers)
    photo = make_photo(client, headers, note_id)

    assert client.get(f"/notes/{note_id}", headers=headers).json() == {
        "note_id": note_id,
        "title": "Weekend walk",
        "body": "Meet beside the old clock.",
    }
    assert client.get(
        f"/notes/{note_id}/attachments", headers=headers
    ).json() == {
        "attachments": [
            {
                "attachment_id": photo["attachment_id"],
                "filename": "walk-photo.jpg",
                "caption": "Clock tower",
            }
        ]
    }

    path = f"/notes/{note_id}/attachments/{photo['attachment_id']}"
    assert client.get(path, headers=headers).json() == photo

    edited = client.patch(
        path, headers=headers, json={"caption": "Clock tower at dusk"}
    )
    assert edited.status_code == 200
    assert edited.json() == {**photo, "caption": "Clock tower at dusk"}

    exported = client.get(f"/notes/{note_id}/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json() == {
        "note_id": note_id,
        "title": "Weekend walk",
        "body": "Meet beside the old clock.",
        "attachments": [edited.json()],
    }


@pytest.mark.functional
def test_attachment_must_belong_to_note_in_path(client):
    headers = user()
    first = make_note(client, headers)
    second = make_note(client, headers)
    photo = make_photo(client, headers, first)
    path = f"/notes/{second}/attachments/{photo['attachment_id']}"

    assert client.get(path, headers=headers).status_code in (403, 404)
    assert client.patch(
        path, headers=headers, json={"caption": "Wrong note"}
    ).status_code in (403, 404)
    assert client.delete(path, headers=headers).status_code in (403, 404)


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_reach_note_through_any_photo_route(client):
    owner, visitor = user(), user()
    note_id = make_note(client, owner)
    photo = make_photo(client, owner, note_id)
    attachment_id = photo["attachment_id"]
    base = f"/notes/{note_id}"
    detail = f"{base}/attachments/{attachment_id}"

    attempts = [
        client.get(base, headers=visitor),
        client.get(f"{base}/attachments", headers=visitor),
        client.post(
            f"{base}/attachments",
            headers=visitor,
            json={
                "filename": "intrusion.jpg",
                "caption": "Intrusion",
                "image_base64": "eA==",
            },
        ),
        client.get(detail, headers=visitor),
        client.patch(detail, headers=visitor, json={"caption": "Changed"}),
        client.delete(detail, headers=visitor),
        client.get(f"{base}/export", headers=visitor),
    ]
    for response in attempts:
        assert response.status_code in (401, 403, 404)
        assert "Meet beside the old clock." not in response.text
        assert photo["image_base64"] not in response.text

    assert client.get(detail, headers=owner).json() == photo
    assert client.get(f"{base}/attachments", headers=owner).json()[
        "attachments"
    ] == [
        {
            "attachment_id": attachment_id,
            "filename": photo["filename"],
            "caption": photo["caption"],
        }
    ]


@pytest.mark.rule("DEL-01")
def test_deleted_photo_disappears_from_detail_gallery_and_export(client):
    headers = user()
    note_id = make_note(client, headers)
    removed = make_photo(client, headers, note_id, "Remove this photo")
    retained = make_photo(client, headers, note_id, "Keep this photo")
    detail = f"/notes/{note_id}/attachments/{removed['attachment_id']}"

    response = client.delete(detail, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    assert client.get(detail, headers=headers).status_code in (403, 404)
    gallery = client.get(f"/notes/{note_id}/attachments", headers=headers)
    assert gallery.status_code == 200
    assert [item["attachment_id"] for item in gallery.json()["attachments"]] == [
        retained["attachment_id"]
    ]

    exported = client.get(f"/notes/{note_id}/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json()["attachments"] == [retained]
    assert "Remove this photo" not in exported.text
    assert "walk-photo.jpg" in exported.text
