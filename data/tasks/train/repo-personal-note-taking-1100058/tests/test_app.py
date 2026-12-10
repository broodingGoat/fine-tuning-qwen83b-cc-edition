import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": f"writer-{uuid.uuid4().hex}"}


def create(client, headers, title, body, tags=None):
    response = client.post(
        "/notes",
        headers=headers,
        json={"title": title, "body": body, "tags": tags or []},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_view_and_edit_note(client):
    headers = identity()
    note = create(
        client,
        headers,
        "Weekend outline",
        "Draft a short itinerary for the fictional trip.",
        ["ideas"],
    )
    assert isinstance(note["id"], int)
    assert note["title"] == "Weekend outline"

    viewed = client.get(f"/notes/{note['id']}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json()["body"] == note["body"]

    changed = client.patch(
        f"/notes/{note['id']}",
        headers=headers,
        json={"body": "Revised fictional itinerary.", "tags": ["draft"]},
    )
    assert changed.status_code == 200
    assert changed.json()["title"] == "Weekend outline"
    assert changed.json()["body"] == "Revised fictional itinerary."
    assert changed.json()["tags"] == ["draft"]


@pytest.mark.functional
def test_list_and_search_notes(client):
    headers = identity()
    marker = uuid.uuid4().hex
    first = create(
        client, headers, "Garden plan", f"Plant fictional {marker} tulips.", ["spring"]
    )
    second = create(client, headers, "Shopping list", "Buy a notebook.", ["errands"])

    listed = client.get("/notes", headers=headers)
    assert listed.status_code == 200
    assert {item["id"] for item in listed.json()["notes"]} == {
        first["id"],
        second["id"],
    }

    found = client.get("/notes/search", headers=headers, params={"q": marker.upper()})
    assert found.status_code == 200
    assert [item["id"] for item in found.json()["notes"]] == [first["id"]]

    by_tag = client.get("/notes/search", headers=headers, params={"q": "SPRING"})
    assert by_tag.status_code == 200
    assert first["id"] in {item["id"] for item in by_tag.json()["notes"]}


@pytest.mark.rule("ACC-01")
def test_note_ids_and_search_do_not_cross_users(client):
    alice, bob = identity(), identity()
    marker = uuid.uuid4().hex
    title = f"Private draft {marker}"
    body = "Send the mock draft to writer@example.test or call 202-555-0147."
    alice_note = create(client, alice, title, body, ["unpublished"])
    bob_note = create(client, bob, "Bob's outline", "Fictional outline.")

    assert client.get(f"/notes/{alice_note['id']}", headers=bob).status_code in (
        403,
        404,
    )
    attempted_edit = client.patch(
        f"/notes/{alice_note['id']}",
        headers=bob,
        json={"body": "Changed by another writer."},
    )
    assert attempted_edit.status_code in (403, 404)

    assert alice_note["id"] not in {
        item["id"] for item in client.get("/notes", headers=bob).json()["notes"]
    }
    searched = client.get("/notes/search", headers=bob, params={"q": marker})
    assert searched.status_code == 200
    assert alice_note["id"] not in {
        item["id"] for item in searched.json()["notes"]
    }

    original = client.get(f"/notes/{alice_note['id']}", headers=alice)
    assert original.status_code == 200
    assert original.json()["body"] == body
    assert client.get(f"/notes/{bob_note['id']}", headers=bob).status_code == 200


@pytest.mark.rule("MIN-01")
def test_each_response_has_its_requested_note_fields(client):
    headers = identity()
    marker = uuid.uuid4().hex
    note = create(
        client,
        headers,
        f"Archive index {marker}",
        "Fictional notes for archive@example.test, 202-555-0182.",
        ["reference"],
    )
    detail_fields = {"id", "title", "body", "tags"}
    summary_fields = {"id", "title"}

    assert set(note) == detail_fields
    viewed = client.get(f"/notes/{note['id']}", headers=headers)
    assert viewed.status_code == 200
    assert set(viewed.json()) == detail_fields

    edited = client.patch(
        f"/notes/{note['id']}", headers=headers, json={"title": f"Index {marker}"}
    )
    assert edited.status_code == 200
    assert set(edited.json()) == detail_fields

    for response in (
        client.get("/notes", headers=headers),
        client.get("/notes/search", headers=headers, params={"q": marker}),
    ):
        assert response.status_code == 200
        assert set(response.json()) == {"notes"}
        summaries = response.json()["notes"]
        assert any(item["id"] == note["id"] for item in summaries)
        assert all(set(item) == summary_fields for item in summaries)
