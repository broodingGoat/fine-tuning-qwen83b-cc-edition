import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def users():
    suffix = uuid.uuid4().hex
    return (
        {"X-User-Id": f"writer-{suffix}"},
        {"X-User-Id": f"reader-{suffix}"},
    )


def make_note(headers, title="Weekend plan", text="Buy tea after the walk."):
    response = client.post(
        "/notes", headers=headers, json={"title": title, "text": text}
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_profile_round_trip(users):
    owner, other = users
    profile = {
        "display_name": "Morgan Vale",
        "email": "morgan@example.test",
        "recovery_phone": "202-555-0142",
    }
    assert client.get("/profile", headers=owner).status_code == 404
    saved = client.put("/profile", headers=owner, json=profile)
    assert saved.status_code == 200
    assert saved.json() == profile
    assert client.get("/profile", headers=owner).json() == profile
    assert client.get("/profile", headers=other).status_code == 404


@pytest.mark.functional
def test_note_create_list_read_and_edit(users):
    owner, _ = users
    created = make_note(owner)
    assert set(created) == {"id", "title", "text"}
    note_id = created["id"]
    assert isinstance(note_id, int)
    assert client.get(f"/notes/{note_id}", headers=owner).json() == created
    listed = client.get("/notes", headers=owner)
    assert listed.status_code == 200
    assert listed.json() == {"notes": [{"id": note_id, "title": "Weekend plan"}]}

    edit = {"title": "Revised plan", "text": "Meet at the station."}
    updated = client.patch(f"/notes/{note_id}", headers=owner, json=edit)
    assert updated.status_code == 200
    assert updated.json() == {"id": note_id, **edit}
    assert client.get(f"/notes/{note_id}", headers=owner).json() == updated.json()


@pytest.mark.rule("ACC-01")
def test_other_account_cannot_read_or_edit_note_by_id(users):
    owner, other = users
    note = make_note(owner, "Draft", "A private draft for tomorrow.")
    note_id = note["id"]

    assert client.get(f"/notes/{note_id}", headers=other).status_code == 404
    changed = client.patch(
        f"/notes/{note_id}",
        headers=other,
        json={"title": "Changed", "text": "Overwritten"},
    )
    assert changed.status_code == 404
    assert client.get(f"/notes/{note_id}", headers=owner).json() == note


@pytest.mark.rule("ACC-01")
def test_note_picker_is_scoped_to_account(users):
    owner, other = users
    first = make_note(owner, "Owner's list", "Owner's note text")
    second = make_note(other, "Other list", "Other note text")
    assert client.get("/notes", headers=owner).json() == {
        "notes": [{"id": first["id"], "title": first["title"]}]
    }
    assert client.get("/notes", headers=other).json() == {
        "notes": [{"id": second["id"], "title": second["title"]}]
    }


@pytest.mark.rule("MIN-01")
def test_note_picker_returns_only_picker_fields(users):
    owner, _ = users
    client.put(
        "/profile",
        headers=owner,
        json={
            "display_name": "Avery Reed",
            "email": "avery@example.test",
            "recovery_phone": "202-555-0183",
        },
    )
    note = make_note(
        owner,
        title="Garden ideas",
        text="The blue notebook has the planting sketch.",
    )
    response = client.get("/notes", headers=owner)
    assert response.status_code == 200
    assert response.json() == {
        "notes": [{"id": note["id"], "title": "Garden ideas"}]
    }


@pytest.mark.rule("MIN-01")
def test_note_picker_stays_a_summary_after_edit(users):
    owner, _ = users
    note = make_note(owner)
    edit = client.patch(
        f"/notes/{note['id']}",
        headers=owner,
        json={"title": "Shopping", "text": "Pick up the handwritten recipe."},
    )
    assert edit.status_code == 200
    response = client.get("/notes", headers=owner)
    assert response.status_code == 200
    assert response.json() == {
        "notes": [{"id": note["id"], "title": "Shopping"}]
    }
