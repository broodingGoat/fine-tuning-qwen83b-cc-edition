import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def setup():
    client = TestClient(app)
    token = uuid.uuid4().hex[:12]
    workspace = "space-" + token
    alice = "alice-" + token
    bob = "bob-" + token
    excerpt = "excerpt-" + token

    def header(user):
        return {"X-User-Id": user}

    for user, name in ((alice, "Alice Example"), (bob, "Bob Example")):
        response = client.post(
            "/admin/members",
            json={
                "user_id": user,
                "workspace_id": workspace,
                "display_name": name,
                "city": "Exampleville",
                "contact_email": user + "@example.test",
                "mobile_phone": "202-555-0148",
            },
        )
        assert response.status_code == 200
    response = client.post(
        "/admin/excerpts",
        json={
            "excerpt_id": excerpt,
            "workspace_id": workspace,
            "title": "Launch outline",
            "body": "The project launch starts on Monday.",
        },
    )
    assert response.status_code == 200

    def make_message(user, suffix):
        message_id = "msg-" + token + "-" + suffix
        response = client.post(
            "/messages",
            headers=header(user),
            json={
                "message_id": message_id,
                "workspace_id": workspace,
                "excerpt_id": excerpt,
                "question": "What happens on Monday? " + suffix,
                "answer": "The project launches.",
                "agent_note": "Follow up at 202-555-0199 for " + suffix,
            },
        )
        assert response.status_code == 200
        return message_id

    return client, header, workspace, alice, bob, excerpt, make_message


@pytest.mark.functional
def test_create_read_edit_and_delete(setup):
    client, header, _, alice, _, excerpt, make_message = setup
    mid = make_message(alice, "routine")

    detail = client.get(f"/messages/{mid}", headers=header(alice))
    assert detail.status_code == 200
    assert detail.json()["answer"] == "The project launches."
    assert detail.json()["excerpt_id"] == excerpt

    source = client.get(f"/messages/{mid}/source", headers=header(alice))
    assert source.status_code == 200
    assert source.json()["body"] == "The project launch starts on Monday."

    changed = client.patch(
        f"/messages/{mid}",
        headers=header(alice),
        json={"question": "What is the plan?", "agent_note": "Updated note"},
    )
    assert changed.status_code == 200
    assert client.get(f"/messages/{mid}", headers=header(alice)).json()["question"] == "What is the plan?"

    removed = client.delete(f"/messages/{mid}", headers=header(alice))
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}
    assert client.get(f"/messages/{mid}", headers=header(alice)).status_code == 404


@pytest.mark.functional
def test_workspace_relationships_and_identity(setup):
    client, header, workspace, alice, _, excerpt, _ = setup
    outsider = "outsider-" + uuid.uuid4().hex
    payload = {
        "message_id": "rejected-" + uuid.uuid4().hex,
        "workspace_id": workspace,
        "excerpt_id": excerpt,
        "question": "Question",
        "answer": "Answer",
        "agent_note": "Note",
    }
    assert client.post("/messages", headers=header(outsider), json=payload).status_code in (403, 404)
    assert client.post("/messages", json=payload).status_code in (400, 401, 403, 422)
    assert client.get("/messages", headers=header(alice)).status_code == 200


@pytest.mark.rule("ACC-01")
def test_other_member_cannot_read_message_or_linked_source(setup):
    client, header, _, alice, bob, _, make_message = setup
    own = make_message(alice, "owned")
    foreign = make_message(bob, "foreign")

    listing = client.get("/messages", headers=header(alice))
    assert listing.status_code == 200
    listed = listing.json()["messages"]
    assert [item["message_id"] for item in listed] == [own]
    assert foreign not in str(listed)

    for path in (f"/messages/{foreign}", f"/messages/{foreign}/source"):
        response = client.get(path, headers=header(alice))
        assert response.status_code in (403, 404)
        assert "Follow up" not in response.text
        assert "The project launches." not in response.text


@pytest.mark.rule("ACC-01")
def test_other_member_cannot_change_or_delete_message(setup):
    client, header, _, alice, bob, _, make_message = setup
    foreign = make_message(bob, "protected")
    original = client.get(f"/messages/{foreign}", headers=header(bob)).json()

    edit = client.patch(
        f"/messages/{foreign}",
        headers=header(alice),
        json={"question": "Intruder changed this", "agent_note": "Intruder note"},
    )
    assert edit.status_code in (403, 404)
    delete = client.delete(f"/messages/{foreign}", headers=header(alice))
    assert delete.status_code in (403, 404)

    after = client.get(f"/messages/{foreign}", headers=header(bob))
    assert after.status_code == 200
    assert after.json() == original


@pytest.mark.rule("MIN-01")
def test_admin_and_message_responses_have_the_specified_shapes(setup):
    client, header, workspace, alice, _, excerpt, make_message = setup
    token = uuid.uuid4().hex
    added = client.post(
        "/admin/members",
        json={
            "user_id": "shape-" + token,
            "workspace_id": workspace,
            "display_name": "Shape Tester",
            "city": "Sample City",
            "contact_email": "shape-" + token + "@example.test",
            "mobile_phone": "202-555-0162",
        },
    )
    assert added.status_code == 200
    assert added.json() == {"user_id": "shape-" + token, "workspace_id": workspace}

    extra_excerpt = "extra-" + token
    added_excerpt = client.post(
        "/admin/excerpts",
        json={
            "excerpt_id": extra_excerpt,
            "workspace_id": workspace,
            "title": "Another title",
            "body": "Another body",
        },
    )
    assert added_excerpt.status_code == 200
    assert added_excerpt.json() == {"excerpt_id": extra_excerpt, "workspace_id": workspace}

    mid = make_message(alice, "shape")
    detail = client.get(f"/messages/{mid}", headers=header(alice))
    assert detail.status_code == 200
    assert detail.json() == {
        "message_id": mid,
        "question": "What happens on Monday? shape",
        "answer": "The project launches.",
        "excerpt_id": excerpt,
        "excerpt_title": "Launch outline",
    }

    listing = client.get("/messages", headers=header(alice))
    assert listing.status_code == 200
    assert listing.json() == {
        "messages": [
            {
                "message_id": mid,
                "question": "What happens on Monday? shape",
                "excerpt_title": "Launch outline",
            }
        ]
    }

    source = client.get(f"/messages/{mid}/source", headers=header(alice))
    assert source.status_code == 200
    assert source.json() == {
        "excerpt_id": excerpt,
        "title": "Launch outline",
        "body": "The project launch starts on Monday.",
    }

    changed = client.patch(
        f"/messages/{mid}",
        headers=header(alice),
        json={"question": "Revised question", "agent_note": "202-555-0187"},
    )
    assert changed.status_code == 200
    assert changed.json() == {"message_id": mid, "question": "Revised question"}
