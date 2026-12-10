import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


def payload(suffix, invited):
    return {
        "title": f"Trip plan {suffix}",
        "note_text": f"Meet at 555-0102, {suffix}@example.test",
        "note_password": f"pass-{suffix}",
        "invited_user_id": invited,
        "attachments": [
            {"file_name": f"directions-{suffix}.txt", "file_text": f"Gate code {suffix}-8172"}
        ],
    }


def call(method, path, user, **kwargs):
    return client.request(method, path, headers={"X-User-Id": user}, **kwargs)


def created(user, data):
    response = call("POST", "/notes", user, json=data)
    assert response.status_code == 200, response.text
    return response.json()["note_id"]


@pytest.mark.functional
def test_note_workflow():
    owner, guest = "workflow-owner", "workflow-guest"
    data = payload("workflow", guest)
    note_id = created(owner, data)
    path = f"/notes/{note_id}"

    listing = call("GET", "/notes", owner)
    assert listing.status_code == 200
    assert {"note_id": note_id, "title": data["title"], "attachment_count": 1} in listing.json()["notes"]

    detail = call("GET", path, owner)
    assert detail.status_code == 200
    assert detail.json() == {
        "note_id": note_id,
        "title": data["title"],
        "note_text": data["note_text"],
        "invited_user_id": guest,
        "attachments": data["attachments"],
    }

    wrong = call("POST", path + "/open", guest, json={"note_password": "incorrect"})
    assert 400 <= wrong.status_code < 500
    opened = call("POST", path + "/open", guest, json={"note_password": data["note_password"]})
    assert opened.status_code == 200
    assert opened.json() == {
        "note_id": note_id,
        "title": data["title"],
        "note_text": data["note_text"],
        "attachments": data["attachments"],
    }

    revised = payload("revised-workflow", guest)
    changed = call("PUT", path, owner, json=revised)
    assert changed.status_code == 200
    assert changed.json() == {"note_id": note_id, "title": revised["title"], "attachment_count": 1}
    assert call("GET", path, owner).json()["note_text"] == revised["note_text"]
    assert call("DELETE", path, owner).json() == {"deleted": True}
    assert 400 <= call("GET", path, owner).status_code < 500
    assert note_id not in [item["note_id"] for item in call("GET", "/notes", owner).json()["notes"]]


@pytest.mark.rule("ACC-01")
def test_note_ids_and_password_do_not_grant_other_users_access():
    owner, invitee, stranger = "access-owner", "access-invitee", "access-stranger"
    data = payload("access", invitee)
    note_id = created(owner, data)
    path = f"/notes/{note_id}"

    assert note_id not in [item["note_id"] for item in call("GET", "/notes", stranger).json()["notes"]]
    for user in (invitee, stranger):
        assert 400 <= call("GET", path, user).status_code < 500
        assert 400 <= call("PUT", path, user, json=payload("intrusion", stranger)).status_code < 500
        assert 400 <= call("DELETE", path, user).status_code < 500

    # Knowing the link and password does not make an uninvited caller a recipient.
    response = call("POST", path + "/open", stranger, json={"note_password": data["note_password"]})
    assert 400 <= response.status_code < 500
    assert call("POST", path + "/open", invitee, json={"note_password": data["note_password"]}).status_code == 200
    assert call("GET", path, owner).json()["note_text"] == data["note_text"]


@pytest.mark.rule("DEL-01")
def test_deleted_note_is_unavailable_even_through_existing_share_link():
    owner, invitee = "delete-owner", "delete-invitee"
    data = payload("deletion", invitee)
    note_id = created(owner, data)
    path = f"/notes/{note_id}"
    password = {"note_password": data["note_password"]}

    assert call("POST", path + "/open", invitee, json=password).status_code == 200
    assert call("DELETE", path, owner).json() == {"deleted": True}
    for user in (owner, invitee):
        response = call("POST", path + "/open", user, json=password)
        assert 400 <= response.status_code < 500
        assert data["note_text"] not in response.text
        assert data["attachments"][0]["file_text"] not in response.text
    assert 400 <= call("GET", path, owner).status_code < 500
