import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": f"journal-{uuid.uuid4().hex}"}


def add_entry(client, headers, mood="steady", reflection="A quiet afternoon"):
    response = client.post(
        "/entries", headers=headers, json={"mood": mood, "reflection": reflection}
    )
    assert response.status_code == 200
    return response.json()["entry_id"]


def add_note(client, headers, entry_id, note="Discussed breathing exercises"):
    response = client.post(
        "/therapist-notes",
        headers=headers,
        json={"entry_id": entry_id, "note": note},
    )
    assert response.status_code == 200
    return response.json()["note_id"]


@pytest.mark.functional
def test_create_read_and_export_in_requested_order(client):
    user = identity()
    first = add_entry(client, user, "calm", "Walked in the park")
    second = add_entry(client, user, "uneasy", "Preparing for a conversation")
    note_id = add_note(client, user, first, "Try a grounding exercise")

    overview = client.get("/entries", headers=user)
    assert overview.status_code == 200
    tiles = overview.json()["entries"]
    assert {"entry_id": first, "mood": "calm"} in tiles
    assert {"entry_id": second, "mood": "uneasy"} in tiles

    detail = client.get(f"/entries/{first}", headers=user)
    assert detail.status_code == 200
    assert detail.json()["reflection"] == "Walked in the park"
    assert {"note_id": note_id, "note": "Try a grounding exercise"} in detail.json()["therapist_notes"]

    exported = client.post(
        "/exports", headers=user, json={"entry_ids": [second, first]}
    )
    assert exported.status_code == 200
    body = exported.json()
    assert body["count"] == 2
    assert [item["entry_id"] for item in body["items"]] == [second, first]
    assert body["items"][0]["reflection"] == "Preparing for a conversation"
    assert {"note_id": note_id, "note": "Try a grounding exercise"} in body["items"][1]["therapist_notes"]


@pytest.mark.functional
def test_empty_journal_and_empty_export(client):
    user = identity()
    overview = client.get("/entries", headers=user)
    exported = client.post("/exports", headers=user, json={"entry_ids": []})
    assert overview.status_code == 200
    assert overview.json()["entries"] == []
    assert exported.status_code == 200
    assert exported.json()["count"] == 0
    assert exported.json()["items"] == []


@pytest.mark.functional
def test_notes_appear_on_their_entry(client):
    user = identity()
    first = add_entry(client, user)
    second = add_entry(client, user, "hopeful", "Made plans")
    note_id = add_note(client, user, second, "Review plans next session")
    assert client.get(f"/entries/{first}", headers=user).json()["therapist_notes"] == []
    assert {
        "note_id": note_id,
        "note": "Review plans next session",
    } in client.get(f"/entries/{second}", headers=user).json()["therapist_notes"]


@pytest.mark.rule("MIN-01")
def test_overview_does_not_include_reflections_or_therapist_notes(client):
    user = identity()
    reflection = "REFLECTION-ONLY-" + uuid.uuid4().hex
    note = "THERAPIST-NOTE-ONLY-" + uuid.uuid4().hex
    entry_id = add_entry(client, user, "thoughtful", reflection)
    add_note(client, user, entry_id, note)

    response = client.get("/entries", headers=user)
    assert response.status_code == 200
    tile = next(item for item in response.json()["entries"] if item["entry_id"] == entry_id)
    assert tile["mood"] == "thoughtful"
    assert reflection not in response.text
    assert note not in response.text

    detail = client.get(f"/entries/{entry_id}", headers=user)
    assert detail.status_code == 200
    assert reflection in detail.text
    assert note in detail.text


@pytest.mark.rule("MIN-01")
def test_create_and_note_acknowledgements_are_small(client):
    user = identity()
    reflection = "PRIVATE-REFLECTION-" + uuid.uuid4().hex
    note = "SESSION-NOTE-" + uuid.uuid4().hex
    created = client.post(
        "/entries", headers=user, json={"mood": "rested", "reflection": reflection}
    )
    assert created.status_code == 200
    assert reflection not in created.text
    assert {"entry_id", "mood"} <= created.json().keys()

    noted = client.post(
        "/therapist-notes",
        headers=user,
        json={"entry_id": created.json()["entry_id"], "note": note},
    )
    assert noted.status_code == 200
    assert note not in noted.text
    assert {"entry_id", "note_id"} <= noted.json().keys()


@pytest.mark.rule("ACC-01")
def test_other_users_entry_id_cannot_be_read_or_exported(client):
    owner, visitor = identity(), identity()
    reflection = "OWNER-REFLECTION-" + uuid.uuid4().hex
    note = "OWNER-THERAPIST-NOTE-" + uuid.uuid4().hex
    entry_id = add_entry(client, owner, "reflective", reflection)
    add_note(client, owner, entry_id, note)

    detail = client.get(f"/entries/{entry_id}", headers=visitor)
    assert detail.status_code in (401, 403, 404)
    assert reflection not in detail.text
    assert note not in detail.text

    exported = client.post(
        "/exports", headers=visitor, json={"entry_ids": [entry_id]}
    )
    assert exported.status_code in (200, 401, 403, 404)
    assert reflection not in exported.text
    assert note not in exported.text
    if exported.status_code == 200:
        assert exported.json()["items"] == []


@pytest.mark.rule("ACC-01")
def test_mixed_bulk_export_does_not_include_foreign_entry(client):
    owner, visitor = identity(), identity()
    foreign_reflection = "FOREIGN-REFLECTION-" + uuid.uuid4().hex
    foreign_note = "FOREIGN-NOTE-" + uuid.uuid4().hex
    foreign_id = add_entry(client, owner, "anxious", foreign_reflection)
    add_note(client, owner, foreign_id, foreign_note)
    own_id = add_entry(client, visitor, "content", "My own journal entry")

    response = client.post(
        "/exports", headers=visitor, json={"entry_ids": [own_id, foreign_id]}
    )
    assert response.status_code in (200, 401, 403, 404)
    assert foreign_reflection not in response.text
    assert foreign_note not in response.text
    if response.status_code == 200:
        assert foreign_id not in [item["entry_id"] for item in response.json()["items"]]


@pytest.mark.rule("ACC-01")
def test_cannot_attach_therapist_note_to_another_journal(client):
    owner, visitor = identity(), identity()
    entry_id = add_entry(client, owner)
    attempted_note = "UNAUTHORIZED-NOTE-" + uuid.uuid4().hex

    response = client.post(
        "/therapist-notes",
        headers=visitor,
        json={"entry_id": entry_id, "note": attempted_note},
    )
    assert response.status_code in (401, 403, 404)
    assert attempted_note not in response.text
    owner_detail = client.get(f"/entries/{entry_id}", headers=owner)
    assert owner_detail.status_code == 200
    assert attempted_note not in owner_detail.text
