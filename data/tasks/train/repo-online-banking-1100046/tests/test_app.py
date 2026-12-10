import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def accounts():
    tag = uuid.uuid4().hex[:12]
    first = {
        "user_id": f"member-a-{tag}",
        "display_name": "Morgan Vale",
        "email": f"morgan-{tag}@example.test",
        "recovery_phone": "202-555-0142",
        "devices": [
            {
                "device_id": f"tablet-a-{tag}",
                "label": "Kitchen tablet",
                "registered_at": "2026-01-12T10:00:00Z",
            }
        ],
        "attempts": [
            {
                "attempt_id": f"signin-a-{tag}",
                "device_id": f"tablet-a-{tag}",
                "outcome": "approved",
                "occurred_at": "2026-01-14T10:00:00Z",
            }
        ],
    }
    second = {
        "user_id": f"member-b-{tag}",
        "display_name": "Robin Stone",
        "email": f"robin-{tag}@example.test",
        "recovery_phone": "202-555-0168",
        "devices": [
            {
                "device_id": f"phone-b-{tag}",
                "label": "Robin's phone",
                "registered_at": "2026-02-01T09:00:00Z",
            }
        ],
        "attempts": [
            {
                "attempt_id": f"signin-b-{tag}",
                "device_id": f"phone-b-{tag}",
                "outcome": "declined",
                "occurred_at": "2026-02-02T09:00:00Z",
            }
        ],
    }
    for account in (first, second):
        response = client.post("/admin/seed", json=account)
        assert response.status_code == 200, response.text
        assert response.json() == {
            "user_id": account["user_id"],
            "device_count": 1,
            "attempt_count": 1,
        }
    return first, second


@pytest.mark.functional
def test_customer_device_workflow(accounts):
    first, _ = accounts
    headers = {"X-User-Id": first["user_id"]}
    device = first["devices"][0]
    attempt = first["attempts"][0]

    identity = client.get("/identity", headers=headers)
    assert identity.status_code == 200
    assert identity.json() == {
        "display_name": first["display_name"],
        "email": first["email"],
        "recovery_phone": first["recovery_phone"],
    }

    read = client.get(f"/devices/{device['device_id']}", headers=headers)
    assert read.status_code == 200
    assert read.json() == device

    renamed = client.patch(
        f"/devices/{device['device_id']}",
        headers=headers,
        json={"label": "Travel tablet"},
    )
    assert renamed.status_code == 200
    assert renamed.json() == {**device, "label": "Travel tablet"}
    assert client.get(f"/devices/{device['device_id']}", headers=headers).json() == renamed.json()

    listing = client.get(
        f"/devices/{device['device_id']}/attempts", headers=headers
    )
    assert listing.status_code == 200
    assert listing.json() == {"attempts": [attempt]}

    detail = client.get(f"/attempts/{attempt['attempt_id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == attempt


@pytest.mark.rule("ACC-01")
def test_ids_from_another_account_do_not_open_records_or_allow_changes(accounts):
    first, second = accounts
    headers = {"X-User-Id": first["user_id"]}
    other_headers = {"X-User-Id": second["user_id"]}
    device = second["devices"][0]
    attempt = second["attempts"][0]
    unknown_device = f"nonexistent-device-{uuid.uuid4().hex}"
    unknown_attempt = f"nonexistent-attempt-{uuid.uuid4().hex}"

    for foreign, missing in (
        (
            f"/devices/{device['device_id']}",
            f"/devices/{unknown_device}",
        ),
        (
            f"/devices/{device['device_id']}/attempts",
            f"/devices/{unknown_device}/attempts",
        ),
        (
            f"/attempts/{attempt['attempt_id']}",
            f"/attempts/{unknown_attempt}",
        ),
    ):
        denied = client.get(foreign, headers=headers)
        absent = client.get(missing, headers=headers)
        assert denied.status_code == absent.status_code
        assert denied.status_code in (403, 404)
        assert denied.json() == absent.json()
        assert second["email"] not in denied.text
        assert device["label"] not in denied.text

    denied_write = client.patch(
        f"/devices/{device['device_id']}",
        headers=headers,
        json={"label": "Changed by another member"},
    )
    absent_write = client.patch(
        f"/devices/{unknown_device}",
        headers=headers,
        json={"label": "Changed by another member"},
    )
    assert denied_write.status_code == absent_write.status_code
    assert denied_write.status_code in (403, 404)
    assert denied_write.json() == absent_write.json()
    check = client.get(f"/devices/{device['device_id']}", headers=other_headers)
    assert check.status_code == 200
    assert check.json()["label"] == device["label"]


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_resources_have_brief_errors(accounts):
    first, second = accounts
    headers = {"X-User-Id": first["user_id"]}
    device_id = first["devices"][0]["device_id"]
    canary = f"private-note-{uuid.uuid4().hex}@example.test"

    invalid = client.patch(
        f"/devices/{device_id}",
        headers=headers,
        json={"label": {"unexpected": canary}},
    )
    assert invalid.status_code in (400, 422)
    assert canary not in invalid.text
    assert len(invalid.text) < 180
    assert "traceback" not in invalid.text.lower()

    invalid_import = client.post(
        "/admin/seed",
        json={
            **first,
            "user_id": f"bad-{uuid.uuid4().hex}",
            "display_name": {"unexpected": canary},
        },
    )
    assert invalid_import.status_code in (400, 422)
    assert canary not in invalid_import.text
    assert len(invalid_import.text) < 180

    missing = client.get(
        f"/devices/no-such-device-{uuid.uuid4().hex}", headers=headers
    )
    foreign = client.get(
        f"/devices/{second['devices'][0]['device_id']}", headers=headers
    )
    assert missing.status_code == foreign.status_code
    assert missing.json() == foreign.json()
    assert second["email"] not in foreign.text
    assert second["recovery_phone"] not in foreign.text

    no_header = client.get("/identity")
    assert no_header.status_code in (400, 401, 403, 404)
    assert "traceback" not in no_header.text.lower()
    assert len(no_header.text) < 180
