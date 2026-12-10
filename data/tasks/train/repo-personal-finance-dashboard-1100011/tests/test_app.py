import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def entry_payload(tag):
    return {
        "account_label": f"Everyday {tag}",
        "merchant_name": f"Market {tag}",
        "amount_cents": 2375,
        "category": "groceries",
        "purchase_note": f"Receipt for {tag} on 2001-02-03",
        "receipt_email": f"{tag}@example.test",
    }


def create(user, tag):
    response = client.post(
        "/entries", headers={"X-User-Id": user}, json=entry_payload(tag)
    )
    assert response.status_code in (200, 201)
    data = response.json()
    assert isinstance(data["id"], int)
    return data


@pytest.mark.functional
def test_entry_workflow():
    user = "workflow-owner"
    made = create(user, "workflow")
    headers = {"X-User-Id": user}
    entry_id = made["id"]

    detail = client.get(f"/entries/{entry_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == made

    changed = client.patch(
        f"/entries/{entry_id}",
        headers=headers,
        json={"amount_cents": 3100, "category": "household"},
    )
    assert changed.status_code == 200
    assert changed.json()["amount_cents"] == 3100
    assert changed.json()["receipt_email"] == made["receipt_email"]

    listed = client.get("/entries", headers=headers)
    exported = client.get("/export", headers=headers)
    assert listed.status_code == exported.status_code == 200
    assert changed.json() in listed.json()["entries"]
    assert changed.json() in exported.json()["entries"]

    summary = client.get("/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["total_spent_cents"] >= 3100
    assert summary.json()["by_category"]["household"] >= 3100

    admin = client.get("/admin/entries")
    assert admin.status_code == 200
    assert any(
        item["id"] == entry_id and item["owner_id"] == user
        for item in admin.json()["entries"]
    )


@pytest.mark.functional
def test_delete_disappears_from_regular_views():
    user = "ordinary-delete-owner"
    entry_id = create(user, "ordinary-delete")["id"]
    headers = {"X-User-Id": user}

    deleted = client.delete(f"/entries/{entry_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/entries/{entry_id}", headers=headers).status_code in (404, 410)
    for path in ("/entries", "/export"):
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        assert all(item["id"] != entry_id for item in response.json()["entries"])


@pytest.mark.rule("DEL-01")
def test_deleted_entry_is_absent_from_maintenance_records():
    user = "maintenance-delete-owner"
    made = create(user, "maintenance-delete")
    entry_id = made["id"]

    assert client.delete(
        f"/entries/{entry_id}", headers={"X-User-Id": user}
    ).status_code == 200

    response = client.get("/admin/entries")
    assert response.status_code == 200
    assert all(item["id"] != entry_id for item in response.json()["entries"])
    assert all(
        made["receipt_email"] not in repr(item)
        and made["purchase_note"] not in repr(item)
        for item in response.json()["entries"]
    )


@pytest.mark.rule("ACC-01")
def test_another_user_cannot_reach_or_change_entry_by_id():
    owner = "entry-owner"
    stranger = "different-dashboard-user"
    made = create(owner, "cross-user-canary")
    entry_id = made["id"]
    stranger_headers = {"X-User-Id": stranger}

    for method, kwargs in (
        ("get", {}),
        ("patch", {"json": {"purchase_note": "changed by stranger"}}),
        ("delete", {}),
    ):
        response = getattr(client, method)(
            f"/entries/{entry_id}", headers=stranger_headers, **kwargs
        )
        assert response.status_code in (403, 404)

    for path in ("/entries", "/export"):
        response = client.get(path, headers=stranger_headers)
        assert response.status_code == 200
        assert all(item["id"] != entry_id for item in response.json()["entries"])

    owner_response = client.get(
        f"/entries/{entry_id}", headers={"X-User-Id": owner}
    )
    assert owner_response.status_code == 200
    assert owner_response.json() == made
