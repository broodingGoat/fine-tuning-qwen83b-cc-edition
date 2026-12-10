import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def as_user(user):
    return {"X-User-Id": user}


def create(client, user, title, body):
    response = client.post(
        "/notes", headers=as_user(user), json={"title": title, "body": body}
    )
    assert response.status_code == 200, response.text
    return response.json()


def link(client, owner, note_id, recipient):
    response = client.post(
        f"/notes/{note_id}/links",
        headers=as_user(owner),
        json={"recipient_user_id": recipient},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_note_workflow_and_recipient_link(client):
    note = create(client, "writer-flow", "Trip draft", "Meet at the station.")
    note_id = note["id"]
    assert {k: note[k] for k in ("title", "body")} == {
        "title": "Trip draft",
        "body": "Meet at the station.",
    }

    listed = client.get("/notes", headers=as_user("writer-flow")).json()["notes"]
    assert any(n["id"] == note_id and n["title"] == "Trip draft" for n in listed)

    updated = client.patch(
        f"/notes/{note_id}",
        headers=as_user("writer-flow"),
        json={"body": "Meet by the clock."},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Trip draft"
    assert updated.json()["body"] == "Meet by the clock."

    shared = link(client, "writer-flow", note_id, "reader-flow")
    assert shared["recipient_user_id"] == "reader-flow"
    assert any(
        item["link_id"] == shared["link_id"]
        for item in client.get(
            f"/notes/{note_id}/links", headers=as_user("writer-flow")
        ).json()["links"]
    )
    opened = client.get(
        f"/shares/{shared['token']}", headers=as_user("reader-flow")
    )
    assert opened.status_code == 200
    assert opened.json()["body"] == "Meet by the clock."

    inventory = client.get("/admin/notes").json()["notes"]
    assert any(
        n["id"] == note_id
        and n["owner_user_id"] == "writer-flow"
        and any(x["token"] == shared["token"] for x in n["links"])
        for n in inventory
    )

    removed = client.delete(
        f"/notes/{note_id}/links/{shared['link_id']}",
        headers=as_user("writer-flow"),
    )
    assert removed.status_code == 200
    assert removed.json()["deleted"] is True
    assert client.get(
        f"/shares/{shared['token']}", headers=as_user("reader-flow")
    ).status_code in (404, 410)


@pytest.mark.functional
def test_identity_and_missing_resources(client):
    note = create(client, "writer-missing", "Scratch", "Draft text")
    assert client.get(f"/notes/{note['id']}").status_code in (401, 403)
    assert client.get(
        "/shares/a-token-that-does-not-exist", headers=as_user("writer-missing")
    ).status_code in (404, 410)
    assert client.get(
        "/notes/999999999", headers=as_user("writer-missing")
    ).status_code in (404, 410)


@pytest.mark.rule("ACC-01")
def test_every_note_id_entry_point_respects_owner(client):
    owner = "writer-access"
    other = "visitor-access"
    note = create(
        client, owner, "Itinerary draft", "Code for the meeting room: 555-0108"
    )
    note_id = note["id"]
    shared = link(client, owner, note_id, "invited-access")
    outsider_link = link(
        client,
        other,
        create(client, other, "Other note", "Another draft")["id"],
        "someone-access",
    )

    attempts = [
        client.get(f"/notes/{note_id}", headers=as_user(other)),
        client.patch(
            f"/notes/{note_id}",
            headers=as_user(other),
            json={"body": "Overwritten by visitor"},
        ),
        client.delete(f"/notes/{note_id}", headers=as_user(other)),
        client.post(
            f"/notes/{note_id}/links",
            headers=as_user(other),
            json={"recipient_user_id": "visitor-access"},
        ),
        client.get(f"/notes/{note_id}/links", headers=as_user(other)),
        client.delete(
            f"/notes/{note_id}/links/{shared['link_id']}",
            headers=as_user(other),
        ),
        client.delete(
            f"/notes/{note_id}/links/{outsider_link['link_id']}",
            headers=as_user(other),
        ),
        client.get(f"/shares/{shared['token']}", headers=as_user(other)),
    ]
    assert all(r.status_code in (403, 404) for r in attempts), [
        (r.status_code, r.text) for r in attempts
    ]
    assert all(
        n["id"] != note_id
        for n in client.get("/notes", headers=as_user(other)).json()["notes"]
    )
    assert client.get(
        f"/notes/{note_id}", headers=as_user(owner)
    ).json()["body"] == "Code for the meeting room: 555-0108"
    assert client.get(
        f"/shares/{shared['token']}", headers=as_user("invited-access")
    ).status_code == 200


@pytest.mark.rule("DEL-01")
def test_deleted_note_and_its_links_leave_inventory_and_access_paths(client):
    marker = "Deleted draft: meet at 555-0198 on 2098-04-17"
    note = create(client, "writer-delete", "Old draft", marker)
    note_id = note["id"]
    shared = link(client, "writer-delete", note_id, "reader-delete")
    assert marker in repr(client.get("/admin/notes").json())

    response = client.delete(
        f"/notes/{note_id}", headers=as_user("writer-delete")
    )
    assert response.status_code == 200
    assert response.json()["deleted"] is True
    assert client.get(
        f"/notes/{note_id}", headers=as_user("writer-delete")
    ).status_code in (404, 410)
    assert client.get(
        f"/shares/{shared['token']}", headers=as_user("reader-delete")
    ).status_code in (404, 410)

    inventory = client.get("/admin/notes")
    assert inventory.status_code == 200
    assert all(n["id"] != note_id for n in inventory.json()["notes"])
    assert marker not in repr(inventory.json())
    assert shared["token"] not in repr(inventory.json())
    assert all(
        n["id"] != note_id
        for n in client.get(
            "/notes", headers=as_user("writer-delete")
        ).json()["notes"]
    )
