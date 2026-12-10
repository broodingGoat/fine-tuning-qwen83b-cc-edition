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


def create(headers, title, content):
    response = client.post(
        "/notes", headers=headers, json={"title": title, "content": content}
    )
    assert response.status_code == 201
    return response.json()


@pytest.mark.functional
def test_create_read_update_and_list():
    headers = user()
    marker = uuid.uuid4().hex
    created = create(headers, f"Draft {marker}", f"First version {marker}")
    note_id = created["id"]
    assert created == {
        "id": note_id,
        "title": f"Draft {marker}",
        "content": f"First version {marker}",
    }

    assert client.get(f"/notes/{note_id}", headers=headers).json() == created
    assert {"id": note_id, "title": f"Draft {marker}"} in client.get(
        "/notes", headers=headers
    ).json()["notes"]

    updated = client.patch(
        f"/notes/{note_id}",
        headers=headers,
        json={"title": f"Revised {marker}", "content": f"New version {marker}"},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "id": note_id,
        "title": f"Revised {marker}",
        "content": f"New version {marker}",
    }
    assert client.get(f"/notes/{note_id}", headers=headers).json() == updated.json()


@pytest.mark.functional
def test_search_export_and_delete():
    headers = user()
    marker = uuid.uuid4().hex
    matching = create(headers, "Weekend plan", f"Take the train {marker}")
    other = create(headers, "Shopping list", "Bread and apples")

    found = client.get("/notes/search", headers=headers, params={"q": marker.upper()})
    assert found.status_code == 200
    assert found.json() == {
        "notes": [{"id": matching["id"], "title": "Weekend plan"}]
    }

    exported = client.get("/notes/export", headers=headers)
    assert exported.status_code == 200
    assert matching in exported.json()["notes"]
    assert other in exported.json()["notes"]

    removed = client.delete(f"/notes/{other['id']}", headers=headers)
    assert removed.status_code == 204
    assert client.get(f"/notes/{other['id']}", headers=headers).status_code == 404


@pytest.mark.rule("DEL-01")
def test_deleted_note_disappears_from_every_workspace_view():
    headers = user()
    marker = uuid.uuid4().hex
    deleted = create(headers, f"Old {marker}", f"Archived text {marker}")
    survivor = create(headers, f"Current {marker}", f"Keep this {marker}")

    assert client.delete(f"/notes/{deleted['id']}", headers=headers).status_code == 204

    listed_ids = {n["id"] for n in client.get("/notes", headers=headers).json()["notes"]}
    exported_ids = {
        n["id"] for n in client.get("/notes/export", headers=headers).json()["notes"]
    }
    search_ids = {
        n["id"]
        for n in client.get(
            "/notes/search", headers=headers, params={"q": marker}
        ).json()["notes"]
    }
    assert deleted["id"] not in listed_ids
    assert deleted["id"] not in exported_ids
    assert deleted["id"] not in search_ids
    assert survivor["id"] in listed_ids & exported_ids & search_ids
    assert client.get(f"/notes/{deleted['id']}", headers=headers).status_code == 404
    assert client.patch(
        f"/notes/{deleted['id']}",
        headers=headers,
        json={"title": "Revived", "content": "Revived text"},
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_note_ids_cannot_cross_workspaces():
    owner, visitor = user(), user()
    marker = uuid.uuid4().hex
    owned = create(owner, f"Owner title {marker}", f"Owner text {marker}")
    visitor_note = create(visitor, f"Visitor title {marker}", "Visitor text")
    note_id = owned["id"]

    assert client.get(f"/notes/{note_id}", headers=visitor).status_code in (403, 404)
    assert client.patch(
        f"/notes/{note_id}",
        headers=visitor,
        json={"title": "Changed by visitor", "content": "Changed"},
    ).status_code in (403, 404)
    assert client.delete(f"/notes/{note_id}", headers=visitor).status_code in (403, 404)

    assert client.get(f"/notes/{note_id}", headers=owner).json() == owned
    assert owned not in client.get("/notes/export", headers=visitor).json()["notes"]
    assert visitor_note in client.get("/notes/export", headers=visitor).json()["notes"]
    assert note_id not in {
        n["id"] for n in client.get("/notes", headers=visitor).json()["notes"]
    }
    assert note_id not in {
        n["id"]
        for n in client.get(
            "/notes/search", headers=visitor, params={"q": marker}
        ).json()["notes"]
    }


@pytest.mark.rule("ACC-01")
def test_each_owner_can_change_and_remove_their_own_note():
    first, second = user(), user()
    a = create(first, "First workspace", "First text")
    b = create(second, "Second workspace", "Second text")

    assert client.patch(
        f"/notes/{a['id']}",
        headers=first,
        json={"title": "First revised", "content": "Revised text"},
    ).status_code == 200
    assert client.get(f"/notes/{b['id']}", headers=second).json() == b
    assert client.delete(f"/notes/{a['id']}", headers=first).status_code == 204
    assert client.get(f"/notes/{b['id']}", headers=second).json() == b
