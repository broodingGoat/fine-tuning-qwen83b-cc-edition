import itertools

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)
_ids = itertools.count(70000)


def seed():
    number = next(_ids)
    row = {
        "membership_id": number,
        "user_id": f"member-{number}",
        "team_name": f"Comet {number}",
        "username": f"comet_{number}",
        "role": "analyst",
        "contact_email": f"comet{number}@example.test",
        "invitation_code": f"COMET-{number}-JOIN",
    }
    response = client.post("/admin/memberships", json=row)
    assert response.status_code == 200
    return row


def as_member(row):
    return {"X-User-Id": row["user_id"]}


@pytest.mark.functional
def test_staff_creation_and_member_card():
    row = seed()
    response = client.get(f"/memberships/{row['membership_id']}", headers=as_member(row))
    assert response.status_code == 200
    assert response.json()["team_name"] == row["team_name"]
    assert response.json()["username"] == row["username"]
    assert response.json()["role"] == row["role"]


@pytest.mark.functional
def test_username_update_and_invite_panel():
    row = seed()
    url = f"/memberships/{row['membership_id']}"
    changed = client.patch(url, headers=as_member(row), json={"username": "new_comet"})
    assert changed.status_code == 200
    assert changed.json()["username"] == "new_comet"
    assert client.get(url, headers=as_member(row)).json()["username"] == "new_comet"

    invite = client.get(f"{url}/invite", headers=as_member(row))
    assert invite.status_code == 200
    assert invite.json()["invitation_code"] == row["invitation_code"]


@pytest.mark.rule("ACC-01")
def test_other_members_cannot_open_or_change_any_membership_panel():
    owner = seed()
    visitor = seed()
    url = f"/memberships/{owner['membership_id']}"
    headers = as_member(visitor)

    for response in (
        client.get(url, headers=headers),
        client.get(f"{url}/invite", headers=headers),
        client.patch(url, headers=headers, json={"username": "taken_over"}),
    ):
        assert response.status_code in (401, 403, 404)
        assert owner["invitation_code"] not in response.text
        assert owner["contact_email"] not in response.text

    card = client.get(url, headers=as_member(owner))
    assert card.status_code == 200
    assert card.json()["username"] == owner["username"]


@pytest.mark.rule("ACC-01")
def test_member_panels_need_an_identity_header():
    row = seed()
    url = f"/memberships/{row['membership_id']}"
    for response in (
        client.get(url),
        client.get(f"{url}/invite"),
        client.patch(url, json={"username": "anonymous_change"}),
    ):
        assert response.status_code in (401, 403, 404)
    assert client.get(url, headers=as_member(row)).json()["username"] == row["username"]


@pytest.mark.rule("MIN-01")
def test_card_and_update_return_card_fields():
    row = seed()
    url = f"/memberships/{row['membership_id']}"
    expected = {"membership_id", "team_name", "username", "role"}

    card = client.get(url, headers=as_member(row))
    assert card.status_code == 200
    assert set(card.json()) == expected

    updated = client.patch(url, headers=as_member(row), json={"username": "fresh_name"})
    assert updated.status_code == 200
    assert set(updated.json()) == expected
    assert updated.json()["username"] == "fresh_name"


@pytest.mark.rule("MIN-01")
def test_invite_panel_and_staff_creation_return_their_named_fields():
    row = seed()
    invite = client.get(
        f"/memberships/{row['membership_id']}/invite", headers=as_member(row)
    )
    assert invite.status_code == 200
    assert set(invite.json()) == {"membership_id", "team_name", "invitation_code"}

    another = {
        "membership_id": next(_ids),
        "user_id": "another-member",
        "team_name": "Orbit",
        "username": "orbit_member",
        "role": "viewer",
        "contact_email": "orbit@example.test",
        "invitation_code": "ORBIT-JOIN",
    }
    created = client.post("/admin/memberships", json=another)
    assert created.status_code == 200
    assert created.json() == {"membership_id": another["membership_id"]}
