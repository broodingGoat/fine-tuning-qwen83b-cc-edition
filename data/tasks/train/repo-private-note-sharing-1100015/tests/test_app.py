import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture
def people():
    suffix = uuid.uuid4().hex
    ids = {role: f"{role}-{suffix}" for role in ("owner", "reader", "stranger")}
    for role, user_id in ids.items():
        response = client.post(
            "/admin/accounts",
            json={
                "user_id": user_id,
                "display_name": f"{role} {suffix}",
                "email": f"{role}-{suffix}@example.test",
                "city": f"City-{role}-{suffix}",
                "recovery_phone": f"+1-202-555-{len(role):04d}",
            },
        )
        assert response.status_code == 200, response.text
    return ids


def headers(user_id):
    return {"X-User-Id": user_id}


def make_note(owner):
    response = client.post(
        "/notes",
        headers=headers(owner),
        json={
            "title": "Notebook title " + uuid.uuid4().hex,
            "body": "Opening sentence. " + uuid.uuid4().hex * 3,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_account_note_and_preview(people):
    owner = people["owner"]
    account = client.get("/account", headers=headers(owner))
    assert account.status_code == 200
    assert account.json()["user_id"] == owner

    note = make_note(owner)
    note_id = note["note_id"]
    assert set(note) == {"note_id", "title", "body"}
    assert client.get(f"/notes/{note_id}", headers=headers(owner)).json() == note

    preview = client.get(f"/notes/{note_id}/preview", headers=headers(owner))
    assert preview.status_code == 200
    assert preview.json() == {
        "note_id": note_id,
        "title": note["title"],
        "excerpt": note["body"][:32],
    }
    assert {"note_id": note_id, "title": note["title"]} in client.get(
        "/notes", headers=headers(owner)
    ).json()


@pytest.mark.functional
def test_invite_and_edit(people):
    note = make_note(people["owner"])
    note_id = note["note_id"]
    invite = client.post(
        f"/notes/{note_id}/shares",
        headers=headers(people["owner"]),
        json={"recipient_id": people["reader"]},
    )
    assert invite.status_code == 200
    assert invite.json() == {"note_id": note_id, "recipient_id": people["reader"]}
    assert client.get(
        f"/notes/{note_id}/shares", headers=headers(people["owner"])
    ).json() == {"recipient_ids": [people["reader"]]}

    changed = client.patch(
        f"/notes/{note_id}",
        headers=headers(people["owner"]),
        json={"title": "Revised title", "body": "Revised body"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "note_id": note_id,
        "title": "Revised title",
        "body": "Revised body",
    }
    assert client.get(f"/notes/{note_id}", headers=headers(people["reader"])).json() == changed.json()
    assert {"note_id": note_id, "title": "Revised title"} in client.get(
        "/notes", headers=headers(people["reader"])
    ).json()


@pytest.mark.rule("ACC-01")
def test_uninvited_account_cannot_access_note_by_id(people):
    note = make_note(people["owner"])
    note_id = note["note_id"]
    stranger = headers(people["stranger"])

    for path in (
        f"/notes/{note_id}",
        f"/notes/{note_id}/preview",
        f"/notes/{note_id}/shares",
    ):
        assert client.get(path, headers=stranger).status_code in (403, 404)

    assert client.patch(
        f"/notes/{note_id}",
        headers=stranger,
        json={"title": "Taken", "body": "Taken"},
    ).status_code in (403, 404)
    assert client.post(
        f"/notes/{note_id}/shares",
        headers=stranger,
        json={"recipient_id": people["stranger"]},
    ).status_code in (403, 404)
    assert all(item["note_id"] != note_id for item in client.get("/notes", headers=stranger).json())
    assert client.get(f"/notes/{note_id}", headers=headers(people["owner"])).json() == note


@pytest.mark.rule("ACC-01")
def test_invited_reader_cannot_manage_shares_or_edit(people):
    note = make_note(people["owner"])
    note_id = note["note_id"]
    client.post(
        f"/notes/{note_id}/shares",
        headers=headers(people["owner"]),
        json={"recipient_id": people["reader"]},
    )
    reader = headers(people["reader"])
    assert client.get(f"/notes/{note_id}", headers=reader).status_code == 200
    assert client.get(f"/notes/{note_id}/preview", headers=reader).status_code == 200
    assert client.get(f"/notes/{note_id}/shares", headers=reader).status_code in (403, 404)
    assert client.patch(
        f"/notes/{note_id}", headers=reader, json={"title": "Changed", "body": "Changed"}
    ).status_code in (403, 404)
    assert client.post(
        f"/notes/{note_id}/shares",
        headers=reader,
        json={"recipient_id": people["stranger"]},
    ).status_code in (403, 404)


@pytest.mark.rule("MIN-01")
def test_account_view_has_its_screen_fields(people):
    response = client.get("/account", headers=headers(people["owner"]))
    assert response.status_code == 200
    assert set(response.json()) == {"user_id", "display_name", "city"}


@pytest.mark.rule("MIN-01")
def test_note_list_and_preview_have_their_screen_fields(people):
    note = make_note(people["owner"])
    note_id = note["note_id"]
    listing = client.get("/notes", headers=headers(people["owner"]))
    assert listing.status_code == 200
    row = next(item for item in listing.json() if item["note_id"] == note_id)
    assert row == {"note_id": note_id, "title": note["title"]}

    preview = client.get(f"/notes/{note_id}/preview", headers=headers(people["owner"]))
    assert preview.status_code == 200
    assert preview.json() == {
        "note_id": note_id,
        "title": note["title"],
        "excerpt": note["body"][:32],
    }
