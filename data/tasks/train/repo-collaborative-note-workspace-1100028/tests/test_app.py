import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    client = TestClient(app)
    response = client.post(
        "/admin/seed",
        json={
            "members": [
                {"id": "u1", "display_name": "Aster One", "email": "aster@example.test", "mobile_phone": "202-555-0101"},
                {"id": "u2", "display_name": "Birch Two", "email": "birch@example.test", "mobile_phone": "202-555-0102"},
                {"id": "u3", "display_name": "Cedar Three", "email": "cedar@example.test", "mobile_phone": "202-555-0103"},
                {"id": "u4", "display_name": "Dahlia Four", "email": "dahlia@example.test", "mobile_phone": "202-555-0104"},
                {"id": "u5", "display_name": "Elm Five", "email": "elm@example.test", "mobile_phone": "202-555-0105"},
                {"id": "u6", "display_name": "Fir Six", "email": "fir@example.test", "mobile_phone": "202-555-0106"},
            ],
            "memberships": [
                {"user_id": "u1", "workspace_id": "alpha", "role": "owner"},
                {"user_id": "u2", "workspace_id": "alpha", "role": "member"},
                {"user_id": "u4", "workspace_id": "alpha", "role": "admin"},
                {"user_id": "u5", "workspace_id": "beta", "role": "owner"},
                {"user_id": "u6", "workspace_id": "beta", "role": "member"},
            ],
        },
    )
    assert response.status_code == 200
    assert response.json() == {"members": 6, "memberships": 5}
    return client


def as_user(user_id):
    return {"X-User-Id": user_id}


def draft(client, message="Join our planning notes"):
    response = client.post(
        "/workspaces/alpha/invitations",
        headers=as_user("u1"),
        json={"invitee_email": "cedar@example.test", "message": message},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_draft_edit_accept(client):
    invitation = draft(client)
    assert invitation == {
        "id": 1,
        "workspace_id": "alpha",
        "invitee_email": "cedar@example.test",
        "message": "Join our planning notes",
        "status": "draft",
    }

    read = client.get("/invitations/1", headers=as_user("u4"))
    assert read.status_code == 200
    assert read.json() == invitation

    edited = client.patch(
        "/invitations/1",
        headers=as_user("u4"),
        json={"message": "Join the revised planning notes"},
    )
    assert edited.status_code == 200
    assert edited.json() == {**invitation, "message": "Join the revised planning notes"}

    accepted = client.post("/invitations/1/accept", headers=as_user("u3"))
    assert accepted.status_code == 200
    assert accepted.json() == {"workspace_id": "alpha", "user_id": "u3", "role": "member"}
    after = client.get("/invitations/1", headers=as_user("u1"))
    assert after.status_code == 200
    assert after.json()["status"] == "accepted"
    assert client.patch(
        "/invitations/1", headers=as_user("u1"), json={"message": "Too late"}
    ).status_code >= 400


@pytest.mark.functional
def test_creation_requires_manager_and_eligible_identity(client):
    payload = {"invitee_email": "cedar@example.test", "message": "Hello"}
    assert client.post(
        "/workspaces/alpha/invitations", headers=as_user("u2"), json=payload
    ).status_code >= 400
    assert client.post(
        "/workspaces/alpha/invitations",
        headers=as_user("u1"),
        json={"invitee_email": "birch@example.test", "message": "Hello"},
    ).status_code >= 400
    assert client.post(
        "/workspaces/alpha/invitations",
        headers=as_user("u1"),
        json={"invitee_email": "unknown@example.test", "message": "Hello"},
    ).status_code >= 400


@pytest.mark.rule("ACC-01")
def test_invitation_id_is_not_authority_to_view_or_change(client):
    invitation = draft(client, "Private planning message for Cedar 73519")
    invitation_id = invitation["id"]
    path = f"/invitations/{invitation_id}"

    for stranger in ("u5", "u6", "u2"):
        seen = client.get(path, headers=as_user(stranger))
        assert 400 <= seen.status_code < 500
        assert "cedar@example.test" not in seen.text
        assert "Private planning message for Cedar 73519" not in seen.text

        changed = client.patch(
            path, headers=as_user(stranger), json={"message": "Unauthorized replacement"}
        )
        assert 400 <= changed.status_code < 500

        accepted = client.post(f"{path}/accept", headers=as_user(stranger))
        assert 400 <= accepted.status_code < 500

    own = client.get(path, headers=as_user("u1"))
    assert own.status_code == 200
    assert own.json() == invitation


@pytest.mark.rule("ERR-01")
def test_failed_invites_do_not_disclose_identity_lookup_results(client):
    missing = client.post(
        "/workspaces/alpha/invitations",
        headers=as_user("u1"),
        json={"invitee_email": "unlisted-8391@example.test", "message": "Hello"},
    )
    already_here = client.post(
        "/workspaces/alpha/invitations",
        headers=as_user("u1"),
        json={"invitee_email": "birch@example.test", "message": "Hello"},
    )
    assert 400 <= missing.status_code < 500
    assert 400 <= already_here.status_code < 500
    assert missing.status_code == already_here.status_code
    assert missing.json() == already_here.json()
    text = missing.text.lower() + already_here.text.lower()
    for value in (
        "unlisted-8391@example.test",
        "birch@example.test",
        "birch two",
        "registered",
        "account",
        "already a member",
        "traceback",
    ):
        assert value not in text


@pytest.mark.rule("ERR-01")
def test_missing_invitation_error_is_short_and_generic(client):
    response = client.get("/invitations/987654", headers=as_user("u1"))
    assert 400 <= response.status_code < 500
    text = response.text.lower()
    assert len(text) < 200
    for value in ("traceback", "keyerror", "file \"/", "sqlite", "cedar@example.test"):
        assert value not in text
