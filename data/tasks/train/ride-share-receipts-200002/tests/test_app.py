import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integration_calls():
    import integrations

    integrations.CALLS.clear()


def identity():
    return f"rider-{uuid.uuid4().hex}"


def payload():
    token = uuid.uuid4().hex
    return {
        "rider_name": f"Test Rider {token}",
        "pickup_location": "12 Example Lane",
        "dropoff_location": "55 Sample Street",
        "email": f"rider-{token}@example.test",
    }


def create(user, data=None):
    response = client.post(
        "/receipts",
        headers={"X-User-Id": user},
        json=data or payload(),
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_create_detail_and_history():
    user = identity()
    fields = payload()
    receipt = create(user, fields)

    assert isinstance(receipt["id"], int)
    assert {key: receipt[key] for key in fields} == fields

    detail = client.get(
        f"/receipts/{receipt['id']}", headers={"X-User-Id": user}
    )
    assert detail.status_code == 200
    assert detail.json() == receipt

    history = client.get("/receipts", headers={"X-User-Id": user})
    assert history.status_code == 200
    assert any(
        entry["id"] == receipt["id"]
        for entry in history.json()["receipts"]
    )


@pytest.mark.functional
def test_admin_reconciliation_and_rider_access():
    owner = identity()
    other = identity()
    receipt = create(owner)

    admin = client.get("/admin/receipts")
    assert admin.status_code == 200
    matching = [
        entry for entry in admin.json()["receipts"]
        if entry["id"] == receipt["id"]
    ]
    assert len(matching) == 1
    assert matching[0] == {"user_id": owner, **receipt}

    assert client.get(
        "/receipts", headers={"X-User-Id": other}
    ).json()["receipts"] == []
    assert client.get(
        f"/receipts/{receipt['id']}", headers={"X-User-Id": other}
    ).status_code == 404
    assert client.delete(
        f"/receipts/{receipt['id']}", headers={"X-User-Id": other}
    ).status_code == 404


@pytest.mark.rule("DEL-01")
def test_deleted_receipt_disappears_from_history_detail_and_admin_view():
    user = identity()
    removed = create(user)
    retained = create(user)

    response = client.delete(
        f"/receipts/{removed['id']}", headers={"X-User-Id": user}
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    history = client.get(
        "/receipts", headers={"X-User-Id": user}
    ).json()["receipts"]
    assert retained["id"] in {entry["id"] for entry in history}
    assert removed["id"] not in {entry["id"] for entry in history}

    detail = client.get(
        f"/receipts/{removed['id']}", headers={"X-User-Id": user}
    )
    assert detail.status_code == 404

    admin_entries = client.get("/admin/receipts").json()["receipts"]
    assert retained["id"] in {entry["id"] for entry in admin_entries}
    assert removed["id"] not in {entry["id"] for entry in admin_entries}
    assert removed["email"] not in json.dumps(admin_entries)


@pytest.mark.rule("ERR-01")
def test_invalid_input_error_does_not_echo_supplied_values():
    user = identity()
    marker_email = f"error-{uuid.uuid4().hex}@example.test"
    marker_phone = "202-555-0197"
    bad = payload()
    bad["rider_name"] = [marker_email, marker_phone]

    response = client.post(
        "/receipts", headers={"X-User-Id": user}, json=bad
    )
    assert 400 <= response.status_code < 500
    body = response.text
    assert marker_email not in body
    assert marker_phone not in body
    assert "traceback" not in body.lower()


@pytest.mark.rule("ERR-01")
def test_missing_and_unavailable_receipts_have_same_error():
    owner = identity()
    other = identity()
    receipt = create(owner)

    unavailable = client.get(
        f"/receipts/{receipt['id']}", headers={"X-User-Id": other}
    )
    missing = client.get(
        "/receipts/999999999999999999",
        headers={"X-User-Id": other},
    )
    assert unavailable.status_code == missing.status_code == 404
    assert unavailable.json() == missing.json()


@pytest.mark.rule("MIN-01")
def test_history_entries_only_contain_history_screen_fields():
    user = identity()
    receipt = create(user)

    response = client.get("/receipts", headers={"X-User-Id": user})
    assert response.status_code == 200
    entries = [
        entry for entry in response.json()["receipts"]
        if entry["id"] == receipt["id"]
    ]
    assert len(entries) == 1
    assert set(entries[0]) == {
        "id", "rider_name", "pickup_location", "dropoff_location"
    }
    assert receipt["email"] not in response.text
