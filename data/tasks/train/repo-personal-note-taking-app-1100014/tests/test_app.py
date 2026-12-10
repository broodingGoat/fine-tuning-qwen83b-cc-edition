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
    return {"X-User-Id": f"writer-{uuid.uuid4().hex}"}


def import_note(headers, *, title="Travel contacts", body="Call before arriving"):
    response = client.post(
        "/notes/import",
        headers=headers,
        json={
            "title": title,
            "body": body,
            "source": "phone-backup",
            "contact_name": "Avery Example",
            "contact_email": "avery@example.test",
            "contact_phone": "202-555-0142",
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_import_read_edit_and_preview():
    headers = user()
    note_id = import_note(headers)
    detail = client.get(f"/notes/{note_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": note_id,
        "title": "Travel contacts",
        "body": "Call before arriving",
        "source": "phone-backup",
        "contact_name": "Avery Example",
        "contact_email": "avery@example.test",
        "contact_phone": "202-555-0142",
    }
    preview = client.get(f"/notes/{note_id}/preview", headers=headers)
    assert preview.status_code == 200
    assert preview.json() == {
        "id": note_id,
        "title": "Travel contacts",
        "excerpt": "Call before arriving",
    }
    edited = client.patch(
        f"/notes/{note_id}",
        headers=headers,
        json={"title": "Updated contacts", "body": "Remember the tickets"},
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Updated contacts"
    assert edited.json()["body"] == "Remember the tickets"
    assert edited.json()["contact_email"] == "avery@example.test"


@pytest.mark.functional
def test_list_search_and_export():
    headers = user()
    note_id = import_note(headers, title="Conference", body="Meet at the east entrance")
    other_id = import_note(headers, title="Groceries", body="Bread and tea")

    listing = client.get("/notes", headers=headers)
    assert listing.status_code == 200
    assert {note["id"] for note in listing.json()["notes"]} == {note_id, other_id}
    assert listing.json()["notes"][0].keys() == {
        "id", "title", "source", "contact_name"
    }

    search = client.get("/notes/search", headers=headers, params={"q": "EAST"})
    assert search.status_code == 200
    assert [note["id"] for note in search.json()["notes"]] == [note_id]

    exported = client.get("/notes/export", headers=headers)
    assert exported.status_code == 200
    assert {note["id"] for note in exported.json()["notes"]} == {note_id, other_id}
    assert all("contact_phone" in note and "body" in note for note in exported.json()["notes"])


@pytest.mark.rule("ACC-01")
def test_note_ids_do_not_grant_access_to_another_writer():
    owner, stranger = user(), user()
    note_id = import_note(
        owner, title="Private itinerary", body="Meet at 14 Cedar Lane"
    )
    own_id = import_note(stranger, title="My own note")
    assert client.get(f"/notes/{own_id}", headers=stranger).status_code == 200

    for path in (f"/notes/{note_id}", f"/notes/{note_id}/preview"):
        response = client.get(path, headers=stranger)
        assert 400 <= response.status_code < 500
        assert "14 Cedar Lane" not in response.text
        assert "avery@example.test" not in response.text

    patch = client.patch(
        f"/notes/{note_id}", headers=stranger, json={"title": "Changed by stranger"}
    )
    assert 400 <= patch.status_code < 500
    deletion = client.delete(f"/notes/{note_id}", headers=stranger)
    assert 400 <= deletion.status_code < 500

    owner_view = client.get(f"/notes/{note_id}", headers=owner)
    assert owner_view.status_code == 200
    assert owner_view.json()["title"] == "Private itinerary"
    for path in ("/notes", "/notes/search", "/notes/export"):
        params = {"q": "Private"} if path.endswith("search") else None
        response = client.get(path, headers=stranger, params=params)
        assert response.status_code == 200
        assert note_id not in {note["id"] for note in response.json()["notes"]}


@pytest.mark.rule("DEL-01")
def test_deleted_import_disappears_from_every_note_surface():
    headers = user()
    note_id = import_note(
        headers, title="Old address", body="Forward mail from 18 Willow Street"
    )
    remaining = import_note(headers, title="Current address", body="Keep this")
    response = client.delete(f"/notes/{note_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": note_id}

    for path in (f"/notes/{note_id}", f"/notes/{note_id}/preview"):
        assert 400 <= client.get(path, headers=headers).status_code < 500

    for path, params in (
        ("/notes", None),
        ("/notes/search", {"q": "Willow"}),
        ("/notes/export", None),
    ):
        response = client.get(path, headers=headers, params=params)
        assert response.status_code == 200
        assert note_id not in {note["id"] for note in response.json()["notes"]}
        assert "18 Willow Street" not in response.text
        assert "avery@example.test" not in response.text or path == "/notes/export"
    export = client.get("/notes/export", headers=headers).json()["notes"]
    assert {note["id"] for note in export} == {remaining}
