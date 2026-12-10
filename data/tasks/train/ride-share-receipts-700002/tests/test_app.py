import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity(label):
    return {"X-User-Id": f"{label}-{uuid.uuid4().hex}"}


def make_receipt(client, headers, label):
    payload = {
        "rider_name": f"Rider {label}",
        "pickup": f"{label} pickup",
        "dropoff": f"{label} dropoff",
        "email": f"{label.lower()}-{uuid.uuid4().hex}@example.test",
    }
    response = client.post("/receipts", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"receipt_id"}
    return response.json()["receipt_id"], payload


@pytest.mark.functional
def test_owner_can_create_and_read_receipts(client):
    owner = identity("owner")
    receipt_id, fields = make_receipt(client, owner, "Morning")
    expected = {"receipt_id": receipt_id, **fields}

    detail = client.get(f"/receipts/{receipt_id}", headers=owner)
    assert detail.status_code == 200
    assert detail.json() == expected

    listing = client.get("/receipts", headers=owner)
    assert listing.status_code == 200
    assert expected in listing.json()["receipts"]

    admin = client.get("/admin/receipts")
    assert admin.status_code == 200
    assert expected in admin.json()["receipts"]


@pytest.mark.functional
def test_share_grants_summary_without_changing_ownership(client):
    owner = identity("sharing-owner")
    viewer = identity("sharing-viewer")
    stranger = identity("sharing-stranger")
    receipt_id, fields = make_receipt(client, owner, "Evening")

    grant = client.post(
        f"/receipts/{receipt_id}/shares",
        headers=owner,
        json={"viewer_user_id": viewer["X-User-Id"]},
    )
    assert grant.status_code == 200
    assert grant.json() == {
        "receipt_id": receipt_id,
        "viewer_user_id": viewer["X-User-Id"],
    }

    summary = {
        "receipt_id": receipt_id,
        "rider_name": fields["rider_name"],
        "pickup": fields["pickup"],
        "dropoff": fields["dropoff"],
    }
    detail = client.get(f"/shared-receipts/{receipt_id}", headers=viewer)
    assert detail.status_code == 200
    assert detail.json() == summary
    assert summary in client.get("/shared-receipts", headers=viewer).json()["receipts"]

    assert client.get(f"/receipts/{receipt_id}", headers=viewer).status_code == 404
    assert client.get(f"/shared-receipts/{receipt_id}", headers=stranger).status_code == 404
    assert all(
        item["receipt_id"] != receipt_id
        for item in client.get("/receipts", headers=viewer).json()["receipts"]
    )


@pytest.mark.functional
def test_delete_removes_rider_access_and_sharing_grant(client):
    owner = identity("deleting-owner")
    viewer = identity("deleting-viewer")
    receipt_id, _ = make_receipt(client, owner, "Late")
    assert client.post(
        f"/receipts/{receipt_id}/shares",
        headers=owner,
        json={"viewer_user_id": viewer["X-User-Id"]},
    ).status_code == 200

    deleted = client.delete(f"/receipts/{receipt_id}", headers=owner)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/receipts/{receipt_id}", headers=owner).status_code == 404
    assert client.get(f"/shared-receipts/{receipt_id}", headers=viewer).status_code == 404
    assert all(
        item["receipt_id"] != receipt_id
        for item in client.get("/shared-receipts", headers=viewer).json()["receipts"]
    )


@pytest.mark.rule("DEL-01")
def test_deleted_receipt_is_absent_from_operations_inventory(client):
    owner = identity("inventory-owner")
    viewer = identity("inventory-viewer")
    receipt_id, fields = make_receipt(client, owner, "GoneTrip")
    assert client.post(
        f"/receipts/{receipt_id}/shares",
        headers=owner,
        json={"viewer_user_id": viewer["X-User-Id"]},
    ).status_code == 200

    assert client.delete(f"/receipts/{receipt_id}", headers=owner).status_code == 200

    inventory = client.get("/admin/receipts")
    assert inventory.status_code == 200
    inventory_text = inventory.text
    assert receipt_id not in inventory_text
    assert fields["email"] not in inventory_text
    assert fields["rider_name"] not in inventory_text
    assert fields["pickup"] not in inventory_text
    assert fields["dropoff"] not in inventory_text
    assert all(
        item["receipt_id"] != receipt_id
        for item in client.get("/receipts", headers=owner).json()["receipts"]
    )
    assert all(
        item["receipt_id"] != receipt_id
        for item in client.get("/shared-receipts", headers=viewer).json()["receipts"]
    )


@pytest.mark.rule("ERR-01")
def test_unavailable_receipts_have_indistinguishable_generic_errors(client):
    owner = identity("error-owner")
    outsider = identity("error-outsider")
    receipt_id, fields = make_receipt(client, owner, "ErrorCanary")
    missing_id = f"missing-{uuid.uuid4().hex}"

    for path in (f"/receipts/{receipt_id}", f"/shared-receipts/{receipt_id}"):
        denied = client.get(path, headers=outsider)
        absent = client.get(path.replace(receipt_id, missing_id), headers=outsider)
        assert denied.status_code == absent.status_code == 404
        assert denied.json() == absent.json()
        for value in (owner["X-User-Id"], fields["email"], *fields.values()):
            assert value not in denied.text

    denied_share = client.post(
        f"/receipts/{receipt_id}/shares",
        headers=outsider,
        json={"viewer_user_id": "someone-555@example.test"},
    )
    absent_share = client.post(
        f"/receipts/{missing_id}/shares",
        headers=outsider,
        json={"viewer_user_id": "someone-555@example.test"},
    )
    assert denied_share.status_code == absent_share.status_code == 404
    assert denied_share.json() == absent_share.json()
    assert owner["X-User-Id"] not in denied_share.text
    assert fields["email"] not in denied_share.text
