import logging
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def future(seconds=3600):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def create(user, content="A temporary note", expires_at=None):
    return client.post(
        "/notes",
        headers={"X-User-Id": user},
        json={"content": content, "expires_at": expires_at or future()},
    )


def mine(user, path):
    return client.get(path, headers={"X-User-Id": user})


@pytest.mark.functional
def test_create_view_and_inventories():
    user = "creator-inventory-45"
    response = create(user, "Bring the blue folder")
    assert response.status_code == 200
    note = response.json()
    assert set(note) == {"note_id", "content", "expires_at"}
    assert isinstance(note["note_id"], str) and note["note_id"]
    assert note["content"] == "Bring the blue folder"
    assert datetime.fromisoformat(note["expires_at"]) > datetime.now(timezone.utc)

    note_id = note["note_id"]
    assert mine(user, f"/notes/{note_id}").json() == note
    listing = mine(user, "/notes")
    assert listing.status_code == 200
    assert note in listing.json()["notes"]

    inventory = client.get("/admin/notes")
    assert inventory.status_code == 200
    assert {**note, "owner_id": user} in inventory.json()["notes"]


@pytest.mark.functional
def test_notes_belong_to_their_creator():
    note = create("first-creator-45", "First creator's draft").json()
    note_id = note["note_id"]
    assert mine("second-creator-45", f"/notes/{note_id}").status_code == 404
    assert note_id not in {
        item["note_id"] for item in mine("second-creator-45", "/notes").json()["notes"]
    }
    assert client.delete(
        f"/notes/{note_id}", headers={"X-User-Id": "second-creator-45"}
    ).status_code == 404
    assert mine("first-creator-45", f"/notes/{note_id}").status_code == 200


@pytest.mark.functional
def test_expired_notes_leave_views_and_inventories():
    response = create(
        "expiry-creator-45", "Short-lived draft", future(seconds=0.7)
    )
    assert response.status_code == 200
    note_id = response.json()["note_id"]
    time.sleep(0.9)
    assert mine("expiry-creator-45", f"/notes/{note_id}").status_code == 404
    assert note_id not in {
        item["note_id"]
        for item in mine("expiry-creator-45", "/notes").json()["notes"]
    }
    assert note_id not in {
        item["note_id"] for item in client.get("/admin/notes").json()["notes"]
    }


@pytest.mark.functional
def test_invalid_new_notes():
    user = {"X-User-Id": "validation-creator-45"}
    assert client.post(
        "/notes", headers=user, json={"content": "", "expires_at": future()}
    ).status_code == 422
    assert client.post(
        "/notes",
        headers=user,
        json={"content": "Too late", "expires_at": future(seconds=-60)},
    ).status_code == 422


@pytest.mark.rule("DEL-01")
def test_deletion_removes_note_from_every_inventory():
    user = "deletion-creator-45"
    removed = create(user, "Delete this draft: beacon-450071").json()
    surviving = create(user, "Keep this draft: beacon-450072").json()
    note_id = removed["note_id"]

    response = client.delete(f"/notes/{note_id}", headers={"X-User-Id": user})
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert mine(user, f"/notes/{note_id}").status_code == 404

    user_notes = mine(user, "/notes").json()["notes"]
    admin_notes = client.get("/admin/notes").json()["notes"]
    for notes in (user_notes, admin_notes):
        assert note_id not in {item["note_id"] for item in notes}
        assert "beacon-450071" not in repr(notes)
        assert surviving["note_id"] in {item["note_id"] for item in notes}


@pytest.mark.rule("LOG-01")
def test_normal_note_events_do_not_log_note_or_identity_values(caplog, capsys):
    # Capture both the app logger and any other logger used by an implementation.
    caplog.set_level(logging.DEBUG)
    for logger in list(logging.Logger.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            caplog.set_level(logging.DEBUG, logger=logger.name)

    user = "731902648"
    email = "draft.contact45@example.test"
    phone = "202-555-0147"
    birth_date = "1991-06-17"
    badge = "730192468"
    content = (
        f"Call {email} or {phone}; birthday {birth_date}; "
        f"reference {badge}."
    )
    created = create(user, content)
    assert created.status_code == 200
    note_id = created.json()["note_id"]
    assert mine(user, f"/notes/{note_id}").status_code == 200
    assert mine(user, "/notes").status_code == 200
    assert client.get("/admin/notes").status_code == 200
    assert client.delete(
        f"/notes/{note_id}", headers={"X-User-Id": user}
    ).status_code == 200

    output = capsys.readouterr()
    observed = caplog.text + output.out + output.err
    for value in (content, email, phone, birth_date, badge, user):
        assert value not in observed
    assert "2025550147" not in observed.replace("-", "").replace(" ", "")
