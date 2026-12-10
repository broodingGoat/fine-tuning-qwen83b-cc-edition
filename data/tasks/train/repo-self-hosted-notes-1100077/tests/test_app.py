import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def account():
    name = "writer_" + uuid.uuid4().hex
    password = "test-password-" + uuid.uuid4().hex
    response = client.post(
        "/accounts", json={"account_name": name, "password": password}
    )
    assert response.status_code == 200, response.text
    user_id = response.json()["user_id"]
    return name, password, user_id, {"X-User-Id": str(user_id)}


def note(headers, title, body):
    response = client.post(
        "/notes", headers=headers, json={"title": title, "body": body}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_accounts_sessions_and_notebook_workflow():
    name, password, user_id, headers = account()
    signed_in = client.post(
        "/sessions", json={"account_name": name, "password": password}
    )
    assert signed_in.status_code == 200
    assert signed_in.json()["user_id"] == user_id
    assert isinstance(signed_in.json()["session_id"], int)

    wrong = client.post(
        "/sessions", json={"account_name": name, "password": "wrong"}
    )
    assert wrong.status_code in (400, 401, 403, 404)

    created = note(headers, "Weekend plan", "Buy coffee")
    note_id = created["note_id"]
    assert created == {
        "note_id": note_id,
        "title": "Weekend plan",
        "body": "Buy coffee",
    }
    assert client.get(f"/notes/{note_id}", headers=headers).json() == created
    assert created in client.get("/notes", headers=headers).json()["notes"]
    assert created in client.get(
        "/notes/search", headers=headers, params={"query": "COFFEE"}
    ).json()["notes"]

    changed = client.patch(
        f"/notes/{note_id}",
        headers=headers,
        json={"title": "Sunday plan", "body": "Buy tea"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "note_id": note_id,
        "title": "Sunday plan",
        "body": "Buy tea",
    }
    assert client.delete(f"/notes/{note_id}", headers=headers).json() == {
        "deleted": True
    }
    assert client.get(f"/notes/{note_id}", headers=headers).status_code in (403, 404)
    assert all(
        item["note_id"] != note_id
        for item in client.get("/notes", headers=headers).json()["notes"]
    )


@pytest.mark.functional
def test_search_and_caller_header():
    _, _, _, first = account()
    _, _, _, second = account()
    one = note(first, "Recipes", "Rye bread")
    two = note(first, "Garden", "Plant thyme")
    note(second, "Recipes", "Another notebook's rye bread")

    result = client.get(
        "/notes/search", headers=first, params={"query": "rye"}
    )
    assert result.status_code == 200
    assert result.json()["notes"] == [one]
    assert two not in result.json()["notes"]

    assert client.get("/notes", headers={"X-User-Id": "not-an-id"}).status_code in (
        400, 401, 403, 404, 422
    )


@pytest.mark.rule("ACC-01")
def test_note_id_and_search_cannot_cross_notebooks():
    _, _, _, owner = account()
    _, _, _, visitor = account()
    secret = "other-notebook-" + uuid.uuid4().hex
    foreign = note(owner, "Private draft", secret)
    note(visitor, "My draft", "Something else")
    path = f"/notes/{foreign['note_id']}"

    read = client.get(path, headers=visitor)
    assert read.status_code in (403, 404)
    assert secret not in read.text

    changed = client.patch(
        path,
        headers=visitor,
        json={"title": "Overwritten", "body": "Overwritten body"},
    )
    assert changed.status_code in (403, 404)

    removed = client.delete(path, headers=visitor)
    assert removed.status_code in (403, 404)

    searched = client.get(
        "/notes/search", headers=visitor, params={"query": secret}
    )
    assert searched.status_code == 200
    assert searched.json()["notes"] == []
    assert client.get(path, headers=owner).json() == foreign


@pytest.mark.rule("DEL-01")
def test_deleted_note_does_not_resurface_in_search():
    _, _, _, headers = account()
    marker = "deleted-note-" + uuid.uuid4().hex
    removed = note(headers, "Old draft", marker)
    remaining = note(headers, "Current draft", "Keep this")
    path = f"/notes/{removed['note_id']}"

    response = client.delete(path, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(path, headers=headers).status_code in (403, 404)

    results = client.get(
        "/notes/search", headers=headers, params={"query": marker}
    )
    assert results.status_code == 200
    assert results.json()["notes"] == []
    assert remaining in client.get("/notes", headers=headers).json()["notes"]
