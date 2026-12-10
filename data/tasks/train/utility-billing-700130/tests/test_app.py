import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def new_account(user=None, **changes):
    tag = uuid.uuid4().hex[:12]
    user = user or f"customer-{tag}"
    payload = {
        "account_holder": f"Casey {tag}",
        "billing_email": f"casey-{tag}@example.test",
        "service_address": f"{tag} River Road",
        "meter_serial": f"WM-{tag}",
        "usage_kwh": 120,
        "usage_gallons": 800,
    }
    payload.update(changes)
    response = client.post("/accounts", headers={"X-User-Id": user}, json=payload)
    assert response.status_code == 200, response.text
    return user, response.json()


@pytest.mark.functional
def test_create_read_and_admin_listing():
    user, account = new_account()
    account_id = account["account_id"]
    assert set(account) == {
        "account_id", "account_holder", "billing_email", "service_address",
        "meter_serial", "usage_kwh", "usage_gallons",
    }
    response = client.get(f"/accounts/{account_id}", headers={"X-User-Id": user})
    assert response.status_code == 200
    assert response.json() == account

    listed = client.get("/admin/accounts").json()["accounts"]
    row = next(row for row in listed if row["account_id"] == account_id)
    assert row == {"owner_user_id": user, **account}


@pytest.mark.functional
def test_usage_cache_refreshes_after_update():
    user, account = new_account()
    account_id = account["account_id"]
    headers = {"X-User-Id": user}
    first = client.get(f"/accounts/{account_id}/usage", headers=headers)
    assert first.status_code == 200
    assert first.json() == {
        "account_id": account_id,
        "account_holder": account["account_holder"],
        "service_address": account["service_address"],
        "usage_kwh": 120,
        "usage_gallons": 800,
    }
    updated = client.put(
        f"/accounts/{account_id}/usage",
        headers=headers,
        json={"usage_kwh": 145, "usage_gallons": 910},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "account_id": account_id, "usage_kwh": 145, "usage_gallons": 910
    }
    cached = client.get(f"/accounts/{account_id}/usage", headers=headers)
    assert cached.status_code == 200
    assert cached.json()["usage_kwh"] == 145
    assert cached.json()["usage_gallons"] == 910
    entries = client.get("/admin/cache").json()["entries"]
    assert next(e for e in entries if e["account_id"] == account_id) == cached.json()


@pytest.mark.functional
def test_delete_removes_account_from_regular_views():
    user, account = new_account()
    account_id = account["account_id"]
    headers = {"X-User-Id": user}
    assert client.get(f"/accounts/{account_id}/usage", headers=headers).status_code == 200
    response = client.delete(f"/accounts/{account_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/accounts/{account_id}", headers=headers).status_code == 404
    assert client.get(f"/accounts/{account_id}/usage", headers=headers).status_code == 404
    assert all(
        row["account_id"] != account_id
        for row in client.get("/admin/accounts").json()["accounts"]
    )


@pytest.mark.rule("DEL-01")
def test_deleted_account_disappears_from_warmed_cache():
    user, account = new_account(
        account_holder=f"Cache Resident {uuid.uuid4().hex}",
        service_address=f"77 {uuid.uuid4().hex} Canal Lane",
    )
    account_id = account["account_id"]
    headers = {"X-User-Id": user}
    assert client.get(f"/accounts/{account_id}/usage", headers=headers).status_code == 200
    assert any(
        row["account_id"] == account_id
        for row in client.get("/admin/cache").json()["entries"]
    )
    assert client.delete(f"/accounts/{account_id}", headers=headers).status_code == 200
    entries = client.get("/admin/cache").json()["entries"]
    assert all(row["account_id"] != account_id for row in entries)
    assert account["account_holder"] not in repr(entries)
    assert account["service_address"] not in repr(entries)


@pytest.mark.rule("DEL-01")
def test_deleting_one_account_preserves_other_cached_snapshots():
    first_user, first = new_account()
    second_user, second = new_account()
    for user, account in ((first_user, first), (second_user, second)):
        assert client.get(
            f"/accounts/{account['account_id']}/usage",
            headers={"X-User-Id": user},
        ).status_code == 200
    assert client.delete(
        f"/accounts/{first['account_id']}",
        headers={"X-User-Id": first_user},
    ).status_code == 200
    entries = client.get("/admin/cache").json()["entries"]
    ids = {entry["account_id"] for entry in entries}
    assert first["account_id"] not in ids
    assert second["account_id"] in ids


@pytest.mark.rule("ERR-01")
def test_invalid_reading_error_does_not_echo_submitted_value():
    user, account = new_account()
    canary = f"fault-contact-{uuid.uuid4().hex}@example.test"
    response = client.put(
        f"/accounts/{account['account_id']}/usage",
        headers={"X-User-Id": user},
        json={"usage_kwh": canary, "usage_gallons": 50},
    )
    assert 400 <= response.status_code < 500
    assert canary not in response.text
    assert "traceback" not in response.text.lower()
    assert "pydantic" not in response.text.lower()


@pytest.mark.rule("ERR-01")
def test_invalid_path_error_does_not_echo_identifier():
    user, _ = new_account()
    canary = f"WM-555-{uuid.uuid4().hex}"
    response = client.get(
        f"/accounts/{canary}",
        headers={"X-User-Id": user},
    )
    assert 400 <= response.status_code < 500
    assert canary not in response.text
    assert "traceback" not in response.text.lower()
