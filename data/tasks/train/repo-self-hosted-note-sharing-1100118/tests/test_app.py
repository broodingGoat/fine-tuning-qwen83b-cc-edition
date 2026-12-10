import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def identity(label):
    suffix = uuid.uuid4().hex
    user_id = f"{label}_{suffix}"
    email = f"{label}.{suffix}@example.test"
    response = client.post(
        "/accounts",
        json={"user_id": user_id, "email": email, "display_name": label},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "user_id": user_id,
        "email": email,
        "display_name": label,
    }
    return user_id, email


def headers(user_id):
    return {"X-User-Id": user_id}


def make_note(user_id, title="Draft", body="A note"):
    response = client.post(
        "/notes", headers=headers(user_id), json={"title": title, "body": body}
    )
    assert response.status_code == 200, response.text
    return response.json()


def save_snapshot(user_id, note_id):
    response = client.post(
        f"/notes/{note_id}/snapshots", headers=headers(user_id), json={}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_snapshots_preserve_versions_and_restore_current_note():
    user_id, _ = identity("writer")
    note = make_note(user_id, "First title", "First body")
    note_id = note["note_id"]
    assert note == {"note_id": note_id, "title": "First title", "body": "First body"}

    first = save_snapshot(user_id, note_id)
    assert first == {
        "snapshot_id": first["snapshot_id"],
        "note_id": note_id,
        "title": "First title",
        "body": "First body",
    }

    changed = client.patch(
        f"/notes/{note_id}",
        headers=headers(user_id),
        json={"title": "Second title", "body": "Second body"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "note_id": note_id,
        "title": "Second title",
        "body": "Second body",
    }
    second = save_snapshot(user_id, note_id)
    assert second["snapshot_id"] != first["snapshot_id"]

    listing = client.get(f"/notes/{note_id}/snapshots", headers=headers(user_id))
    assert listing.status_code == 200
    assert listing.json() == {
        "snapshots": [
            {
                "snapshot_id": first["snapshot_id"],
                "note_id": note_id,
                "title": "First title",
            },
            {
                "snapshot_id": second["snapshot_id"],
                "note_id": note_id,
                "title": "Second title",
            },
        ]
    }

    old = client.get(
        f"/notes/{note_id}/snapshots/{first['snapshot_id']}",
        headers=headers(user_id),
    )
    assert old.status_code == 200
    assert old.json() == first

    restored = client.post(
        f"/notes/{note_id}/snapshots/{first['snapshot_id']}/restore",
        headers=headers(user_id),
        json={},
    )
    assert restored.status_code == 200
    assert restored.json() == {
        "note_id": note_id,
        "title": "First title",
        "body": "First body",
    }
    current = client.get(f"/notes/{note_id}", headers=headers(user_id))
    assert current.json() == restored.json()
    still_saved = client.get(
        f"/notes/{note_id}/snapshots/{second['snapshot_id']}",
        headers=headers(user_id),
    )
    assert still_saved.json() == second


@pytest.mark.functional
def test_accounts_are_required_and_ids_are_unique():
    user_id, email = identity("member")
    assert client.post(
        "/notes", json={"title": "Untitled", "body": "Text"}
    ).status_code == 401
    assert client.post(
        "/notes",
        headers=headers("unknown_" + uuid.uuid4().hex),
        json={"title": "Untitled", "body": "Text"},
    ).status_code == 401
    assert client.post(
        "/accounts",
        json={
            "user_id": user_id,
            "email": "different." + uuid.uuid4().hex + "@example.test",
            "display_name": "Another",
        },
    ).status_code == 409
    assert client.post(
        "/accounts",
        json={
            "user_id": "different_" + uuid.uuid4().hex,
            "email": email,
            "display_name": "Another",
        },
    ).status_code == 409


@pytest.mark.rule("ACC-01")
def test_another_account_cannot_use_note_routes():
    owner, _ = identity("owner")
    visitor, _ = identity("visitor")
    note = make_note(owner, "Owner heading", "Owner-only note body")
    note_id = note["note_id"]
    saved = save_snapshot(owner, note_id)

    requests = [
        client.get(f"/notes/{note_id}", headers=headers(visitor)),
        client.patch(
            f"/notes/{note_id}",
            headers=headers(visitor),
            json={"title": "Changed", "body": "Changed"},
        ),
        client.get(f"/notes/{note_id}/snapshots", headers=headers(visitor)),
        client.post(f"/notes/{note_id}/snapshots", headers=headers(visitor), json={}),
    ]
    for response in requests:
        assert 400 <= response.status_code < 500, response.text
        assert "Owner-only note body" not in response.text

    assert client.get(
        f"/notes/{note_id}", headers=headers(owner)
    ).json() == note
    listing = client.get(f"/notes/{note_id}/snapshots", headers=headers(owner))
    assert len(listing.json()["snapshots"]) == 1
    assert listing.json()["snapshots"][0]["snapshot_id"] == saved["snapshot_id"]


@pytest.mark.rule("ACC-01")
def test_snapshot_detail_and_restore_check_the_note_owner():
    owner, _ = identity("snapshot_owner")
    visitor, _ = identity("snapshot_visitor")
    note = make_note(owner, "Earlier", "A unique saved passage")
    note_id = note["note_id"]
    saved = save_snapshot(owner, note_id)
    client.patch(
        f"/notes/{note_id}",
        headers=headers(owner),
        json={"title": "Current", "body": "Current passage"},
    )

    detail = client.get(
        f"/notes/{note_id}/snapshots/{saved['snapshot_id']}",
        headers=headers(visitor),
    )
    restore = client.post(
        f"/notes/{note_id}/snapshots/{saved['snapshot_id']}/restore",
        headers=headers(visitor),
        json={},
    )
    for response in (detail, restore):
        assert 400 <= response.status_code < 500, response.text
        assert "A unique saved passage" not in response.text

    current = client.get(f"/notes/{note_id}", headers=headers(owner))
    assert current.json() == {
        "note_id": note_id,
        "title": "Current",
        "body": "Current passage",
    }


@pytest.mark.rule("ERR-01")
def test_duplicate_email_error_does_not_describe_existing_account():
    owner, email = identity("existing_member")
    response = client.post(
        "/accounts",
        json={
            "user_id": "new_" + uuid.uuid4().hex,
            "email": email,
            "display_name": "New member",
        },
    )
    assert response.status_code == 409
    assert "detail" in response.json()
    assert email not in response.text
    assert owner not in response.text
    assert "existing_member" not in response.text.lower()
    assert "traceback" not in response.text.lower()


@pytest.mark.rule("ERR-01")
def test_failed_note_lookup_does_not_describe_a_note():
    owner, _ = identity("note_owner")
    other, _ = identity("note_reader")
    note = make_note(owner, "Unpublished heading", "Distinct unpublished passage")
    response = client.get(f"/notes/{note['note_id']}", headers=headers(other))
    assert 400 <= response.status_code < 500
    assert "detail" in response.json()
    assert "Unpublished heading" not in response.text
    assert "Distinct unpublished passage" not in response.text
    assert "traceback" not in response.text.lower()
