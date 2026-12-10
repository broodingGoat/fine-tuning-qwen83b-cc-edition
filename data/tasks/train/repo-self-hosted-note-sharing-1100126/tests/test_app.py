import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def account():
    token = uuid.uuid4().hex
    email = f"writer-{token}@example.test"
    response = client.post(
        "/accounts", json={"handle": f"writer-{token}", "email": email}
    )
    assert response.status_code == 200, response.text
    return {"headers": {"X-User-Id": response.json()["user_id"]}, "email": email}


def note(user, title="An ordinary title", body="An ordinary note body"):
    response = client.post(
        "/notes", headers=user["headers"], json={"title": title, "body": body}
    )
    assert response.status_code == 200, response.text
    return response.json()["note_id"]


@pytest.mark.functional
def test_note_views_and_edit():
    writer = account()
    note_id = note(writer, "Weekend plan", "Gather ideas for Saturday.")
    headers = writer["headers"]

    assert client.get(f"/notes/{note_id}", headers=headers).json() == {
        "note_id": note_id,
        "title": "Weekend plan",
        "body": "Gather ideas for Saturday.",
    }
    assert {"note_id": note_id, "title": "Weekend plan"} in client.get(
        "/notes", headers=headers
    ).json()["notes"]

    changed = client.patch(
        f"/notes/{note_id}",
        headers=headers,
        json={"title": "Revised plan", "body": "x" * 50},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "note_id": note_id,
        "title": "Revised plan",
        "body": "x" * 50,
    }
    card = client.get(f"/notes/{note_id}/card", headers=headers)
    assert card.status_code == 200
    assert card.json() == {
        "note_id": note_id,
        "title": "Revised plan",
        "excerpt": "x" * 40,
    }


@pytest.mark.functional
def test_digest_after_choice():
    writer = account()
    note(writer, "First digest title")
    headers = writer["headers"]

    saved = client.put(
        "/me/preferences", headers=headers, json={"digest_opt_in": True}
    )
    assert saved.status_code == 200
    assert saved.json() == {"digest_opt_in": True}
    assert client.get("/me/preferences", headers=headers).json() == {
        "digest_opt_in": True
    }

    sent = client.post("/me/digest/send", headers=headers)
    assert sent.status_code == 200
    assert sent.json() == {"sent": True}
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == writer["email"]
    assert emails[0]["subject"] == "Your notes digest"
    assert "First digest title" in emails[0]["body"]


@pytest.mark.rule("ACC-01")
def test_note_id_cannot_open_another_writers_views_or_change_note():
    author = account()
    visitor = account()
    secret_title = "Only-the-author-title-" + uuid.uuid4().hex
    secret_body = "Only-the-author-body-" + uuid.uuid4().hex
    note_id = note(author, secret_title, secret_body)

    listing = client.get("/notes", headers=visitor["headers"])
    assert listing.status_code == 200
    assert note_id not in [item["note_id"] for item in listing.json()["notes"]]

    for path in (f"/notes/{note_id}", f"/notes/{note_id}/card"):
        response = client.get(path, headers=visitor["headers"])
        assert response.status_code in (403, 404)
        assert secret_title not in response.text
        assert secret_body not in response.text

    edit = client.patch(
        f"/notes/{note_id}",
        headers=visitor["headers"],
        json={"title": "Visitor edit", "body": "Visitor replacement"},
    )
    assert edit.status_code in (403, 404)
    original = client.get(f"/notes/{note_id}", headers=author["headers"])
    assert original.json()["title"] == secret_title
    assert original.json()["body"] == secret_body


@pytest.mark.rule("CON-01")
def test_digest_needs_a_current_yes_from_each_account():
    writer = account()
    other = account()
    note(writer, "Writer's digest title")
    note(other, "Other writer's title")
    headers = writer["headers"]

    assert client.get("/me/preferences", headers=headers).json() == {
        "digest_opt_in": False
    }
    assert client.post("/me/digest/send", headers=headers).json() == {
        "sent": False
    }
    assert integrations.calls("email") == []

    assert client.put(
        "/me/preferences", headers=headers, json={"digest_opt_in": True}
    ).json() == {"digest_opt_in": True}
    assert client.post("/me/digest/send", headers=headers).json() == {
        "sent": True
    }
    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0]["to"] == writer["email"]
    assert "Other writer's title" not in integrations.calls("email")[0]["body"]

    assert client.put(
        "/me/preferences", headers=headers, json={"digest_opt_in": False}
    ).json() == {"digest_opt_in": False}
    assert client.get("/me/preferences", headers=headers).json() == {
        "digest_opt_in": False
    }
    assert client.post("/me/digest/send", headers=headers).json() == {
        "sent": False
    }
    assert len(integrations.calls("email")) == 1

    assert client.get("/me/preferences", headers=other["headers"]).json() == {
        "digest_opt_in": False
    }
    assert client.post("/me/digest/send", headers=other["headers"]).json() == {
        "sent": False
    }
    assert len(integrations.calls("email")) == 1
