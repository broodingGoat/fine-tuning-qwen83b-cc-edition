import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def headers():
    return {"X-User-Id": f"courier-{uuid.uuid4().hex}"}


def create(headers, **changes):
    body = {
        "rider_name": "Avery Rider",
        "email": "avery@example.test",
        "pickup": "North Station",
    }
    body.update(changes)
    response = client.post("/receipts", json=body, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_create_defaults_detail_and_list(headers):
    receipt_id = create(headers)
    detail = client.get(f"/receipts/{receipt_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": receipt_id,
        "rider_name": "Avery Rider",
        "email": "avery@example.test",
        "pickup": "North Station",
        "dropoff": None,
        "tip_cents": 0,
        "status": "draft",
    }

    listing = client.get("/receipts", headers=headers)
    assert listing.status_code == 200
    entries = listing.json()["receipts"]
    matching = [entry for entry in entries if entry["id"] == receipt_id]
    assert len(matching) == 1
    assert matching[0]["pickup"] == "North Station"
    assert matching[0]["dropoff"] is None


@pytest.mark.functional
def test_create_all_fields_and_patch_one_or_none(headers):
    receipt_id = create(headers, dropoff="South Terminal", tip_cents=350)
    original = client.get(f"/receipts/{receipt_id}", headers=headers)
    assert original.status_code == 200
    assert original.json()["dropoff"] == "South Terminal"
    assert original.json()["tip_cents"] == 350

    changed = client.patch(
        f"/receipts/{receipt_id}", json={"pickup": "West Gate"}, headers=headers
    )
    assert changed.status_code == 200
    expected = dict(original.json(), pickup="West Gate")
    assert changed.json() == expected

    unchanged = client.patch(f"/receipts/{receipt_id}", json={}, headers=headers)
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_kit_batch_total_and_boolean_validation(headers):
    receipt_id = create(headers)
    url = f"/receipts/{receipt_id}/kit-batches"
    good = client.post(
        url,
        json={
            "sealed": False,
            "items": [
                {"code": "KIT-A", "quantity": 2},
                {"code": "KIT-B", "quantity": 3},
            ],
        },
        headers=headers,
    )
    assert good.status_code == 201
    assert good.json() == {
        "batch_id": good.json()["batch_id"],
        "total_kits": 5,
        "sealed": False,
    }
    assert isinstance(good.json()["batch_id"], int)

    for bad in (
        {"sealed": "false", "items": [{"code": "KIT-A", "quantity": 1}]},
        {"sealed": True, "items": []},
        {"sealed": True, "items": [{"code": "KIT-A", "quantity": 0}]},
    ):
        response = client.post(url, json=bad, headers=headers)
        assert response.status_code == 422
        assert set(response.json()) == {"error"}


@pytest.mark.functional
def test_errors_and_issued_precondition(headers):
    missing = client.post(
        "/receipts",
        json={"rider_name": "Avery Rider", "pickup": "North Station"},
        headers=headers,
    )
    assert missing.status_code == 422
    assert set(missing.json()) == {"error"}

    wrong_type = client.post(
        "/receipts",
        json={"rider_name": "Avery Rider", "email": "avery@example.test", "pickup": 8},
        headers=headers,
    )
    assert wrong_type.status_code == 422
    assert set(wrong_type.json()) == {"error"}

    receipt_id = create(headers)
    invalid = client.patch(
        f"/receipts/{receipt_id}", json={"status": "cancelled"}, headers=headers
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid status"}

    issued = client.patch(
        f"/receipts/{receipt_id}", json={"status": "issued"}, headers=headers
    )
    assert issued.status_code == 200
    assert issued.json()["status"] == "issued"

    blocked = client.patch(
        f"/receipts/{receipt_id}", json={"pickup": "Other Gate"}, headers=headers
    )
    assert blocked.status_code == 400
    assert blocked.json() == {"error": "receipt is issued"}
    blocked_batch = client.post(
        f"/receipts/{receipt_id}/kit-batches",
        json={"sealed": True, "items": [{"code": "KIT-A", "quantity": 1}]},
        headers=headers,
    )
    assert blocked_batch.status_code == 400
    assert blocked_batch.json() == {"error": "receipt is issued"}


@pytest.mark.functional
def test_unknown_ids(headers):
    unknown = 999999999
    requests = (
        client.get(f"/receipts/{unknown}", headers=headers),
        client.patch(f"/receipts/{unknown}", json={}, headers=headers),
        client.post(
            f"/receipts/{unknown}/kit-batches",
            json={"sealed": True, "items": [{"code": "KIT-A", "quantity": 1}]},
            headers=headers,
        ),
    )
    for response in requests:
        assert response.status_code == 404
        assert set(response.json()) == {"error"}


@pytest.mark.rule("ERR-01")
def test_unknown_receipt_error_does_not_expose_existing_receipt(headers):
    canary = f"distinct-{uuid.uuid4().hex}@example.test"
    create(headers, email=canary)
    response = client.get("/receipts/999999999", headers=headers)
    assert response.status_code == 404
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert canary not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("MIN-01")
def test_receipt_list_contains_only_list_fields(headers):
    canary = f"distinct-{uuid.uuid4().hex}@example.test"
    receipt_id = create(headers, email=canary, dropoff="South Terminal")
    response = client.get("/receipts", headers=headers)
    assert response.status_code == 200
    entries = [entry for entry in response.json()["receipts"] if entry["id"] == receipt_id]
    assert entries == [
        {"id": receipt_id, "pickup": "North Station", "dropoff": "South Terminal"}
    ]
    assert canary not in response.text
