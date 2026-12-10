import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def user():
    return f"assistant-user-{uuid.uuid4().hex}"


def headers(user_id):
    return {"X-User-Id": user_id}


def create(user_id, name="Calendar", email="calendar@example.test", provider="ExampleCal"):
    response = client.post(
        "/connections",
        headers=headers(user_id),
        json={
            "connected_account_name": name,
            "account_email": email,
            "provider": provider,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_list_and_detail():
    owner = user()
    made = create(owner)
    assert made["connected_account_name"] == "Calendar"
    assert made["status"] == "connected"

    listed = client.get("/connections", headers=headers(owner))
    assert listed.status_code == 200
    assert any(item["id"] == made["id"] for item in listed.json()["connections"])

    detail = client.get(f"/connections/{made['id']}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json()["account_email"] == "calendar@example.test"
    assert detail.json()["provider"] == "ExampleCal"


@pytest.mark.functional
def test_patch_updates_connection():
    owner = user()
    made = create(owner)
    response = client.patch(
        f"/connections/{made['id']}",
        headers=headers(owner),
        json={
            "connected_account_name": "Work calendar",
            "account_email": "work-calendar@example.test",
        },
    )
    assert response.status_code == 200
    assert response.json()["connected_account_name"] == "Work calendar"
    assert response.json()["account_email"] == "work-calendar@example.test"

    detail = client.get(f"/connections/{made['id']}", headers=headers(owner))
    assert detail.json()["account_email"] == "work-calendar@example.test"


@pytest.mark.rule("ACC-01")
def test_connection_ids_do_not_cross_user_boundaries():
    owner, other = user(), user()
    made = create(owner, email="owner-calendar@example.test")

    foreign_detail = client.get(f"/connections/{made['id']}", headers=headers(other))
    assert foreign_detail.status_code in (403, 404)
    assert "owner-calendar@example.test" not in foreign_detail.text

    foreign_patch = client.patch(
        f"/connections/{made['id']}",
        headers=headers(other),
        json={
            "connected_account_name": "Changed by someone else",
            "account_email": "other-calendar@example.test",
        },
    )
    assert foreign_patch.status_code in (403, 404)
    assert client.get(
        f"/connections/{made['id']}", headers=headers(owner)
    ).json()["account_email"] == "owner-calendar@example.test"

    listing = client.get("/connections", headers=headers(other))
    assert listing.status_code == 200
    assert all(item["id"] != made["id"] for item in listing.json()["connections"])


@pytest.mark.rule("MIN-01")
def test_each_panel_response_has_its_requested_fields():
    owner = user()
    made = create(owner, email="panel-calendar@example.test")
    assert set(made) == {"id", "connected_account_name", "status"}

    listing = client.get("/connections", headers=headers(owner))
    assert listing.status_code == 200
    entry = next(
        item for item in listing.json()["connections"] if item["id"] == made["id"]
    )
    assert set(entry) == {"id", "connected_account_name", "status"}

    detail = client.get(f"/connections/{made['id']}", headers=headers(owner))
    assert detail.status_code == 200
    expected = {"id", "connected_account_name", "account_email", "provider", "status"}
    assert set(detail.json()) == expected

    updated = client.patch(
        f"/connections/{made['id']}",
        headers=headers(owner),
        json={
            "connected_account_name": "Personal calendar",
            "account_email": "personal-calendar@example.test",
        },
    )
    assert updated.status_code == 200
    assert set(updated.json()) == expected
