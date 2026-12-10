import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def make_note(user, title, body, email):
    response = client.post(
        "/notes",
        headers=headers(user),
        json={"title": title, "body": body, "collaborator_email": email},
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_create_list_and_read_note():
    user = "author_create"
    note_id = make_note(
        user, "Launch outline", "Draft the opening section.",
        "editor-create@example.test",
    )

    listing = client.get("/notes", headers=headers(user))
    assert listing.status_code == 200
    assert any(
        note["id"] == note_id and note["title"] == "Launch outline"
        for note in listing.json()["notes"]
    )

    detail = client.get(f"/notes/{note_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": note_id,
        "title": "Launch outline",
        "body": "Draft the opening section.",
        "collaborator_email": "editor-create@example.test",
    }


@pytest.mark.functional
def test_update_delete_and_admin_count():
    user = "author_edit"
    before = client.get("/admin/note-count").json()["count"]
    note_id = make_note(user, "First draft", "Old paragraph", None)
    assert client.get("/admin/note-count").json()["count"] == before + 1

    changed = client.patch(
        f"/notes/{note_id}",
        headers=headers(user),
        json={
            "title": "Revised draft",
            "body": "New paragraph",
            "collaborator_email": "editor-edit@example.test",
        },
    )
    assert changed.status_code == 200
    assert changed.json()["title"] == "Revised draft"
    assert client.get(f"/notes/{note_id}", headers=headers(user)).json()["body"] == "New paragraph"

    removed = client.delete(f"/notes/{note_id}", headers=headers(user))
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}
    assert client.get(f"/notes/{note_id}", headers=headers(user)).status_code in (403, 404)
    assert client.get("/admin/note-count").json()["count"] == before


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_change_or_delete_note_by_id():
    owner = "owner_access"
    stranger = "stranger_access"
    note_id = make_note(
        owner, "Private planning", "The original planning text.",
        "planning-partner@example.test",
    )

    other_listing = client.get("/notes", headers=headers(stranger))
    assert other_listing.status_code == 200
    assert note_id not in {note["id"] for note in other_listing.json()["notes"]}

    read = client.get(f"/notes/{note_id}", headers=headers(stranger))
    assert read.status_code in (403, 404)

    changed = client.patch(
        f"/notes/{note_id}",
        headers=headers(stranger),
        json={
            "title": "Changed by stranger",
            "body": "Replacement text",
            "collaborator_email": "stranger-partner@example.test",
        },
    )
    assert changed.status_code in (403, 404)

    removed = client.delete(f"/notes/{note_id}", headers=headers(stranger))
    assert removed.status_code in (403, 404)

    original = client.get(f"/notes/{note_id}", headers=headers(owner))
    assert original.status_code == 200
    assert original.json() == {
        "id": note_id,
        "title": "Private planning",
        "body": "The original planning text.",
        "collaborator_email": "planning-partner@example.test",
    }


@pytest.mark.rule("MIN-01")
def test_note_summary_responses_have_summary_fields():
    user = "author_summaries"
    created = client.post(
        "/notes",
        headers=headers(user),
        json={
            "title": "Meeting ideas",
            "body": "Discuss the prototype in detail.",
            "collaborator_email": "ideas-partner@example.test",
        },
    )
    assert created.status_code == 200
    note_id = created.json()["id"]
    assert created.json() == {"id": note_id, "title": "Meeting ideas"}

    listing = client.get("/notes", headers=headers(user))
    assert listing.status_code == 200
    entry = next(n for n in listing.json()["notes"] if n["id"] == note_id)
    assert entry == {"id": note_id, "title": "Meeting ideas"}

    changed = client.patch(
        f"/notes/{note_id}",
        headers=headers(user),
        json={
            "title": "Meeting plan",
            "body": "Review the new prototype.",
            "collaborator_email": "revised-partner@example.test",
        },
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": note_id, "title": "Meeting plan"}


@pytest.mark.rule("MIN-01")
def test_detail_contains_the_fields_needed_to_open_a_note():
    user = "author_detail"
    note_id = make_note(user, "Sketch", "A complete note body.", None)
    response = client.get(f"/notes/{note_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "id": note_id,
        "title": "Sketch",
        "body": "A complete note body.",
        "collaborator_email": None,
    }
