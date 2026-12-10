import json
import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


client = TestClient(app)
EXPORT_FIELDS = {
    "account_id",
    "account_holder",
    "service_address",
    "usage_kwh",
    "usage_gallons",
}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def new_account(user_id=None, **changes):
    token = uuid.uuid4().hex
    data = {
        "account_id": "acct-" + token,
        "user_id": user_id or "resident-" + token,
        "account_holder": "Morgan Example " + token,
        "service_address": "41 Sample Quay, Example City " + token,
        "meter_serial": "MTR-" + token,
        "usage_kwh": 428.5,
        "usage_gallons": 1720.0,
        "billing_email": token + "@example.test",
        "contact_phone": "555-010-2345",
        "meter_notes": "Field visit note " + token,
    }
    data.update(changes)
    response = client.post("/admin/accounts", json=data)
    assert response.status_code in (200, 201), response.text
    assert response.json()["account_id"] == data["account_id"]
    return data


def rows(path, user_id=None):
    headers = {"X-User-Id": user_id} if user_id else {}
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert isinstance(result["accounts"], list)
    return result["accounts"]


def find(account_rows, account_id):
    return next((r for r in account_rows if r.get("account_id") == account_id), None)


@pytest.mark.functional
def test_bulk_worksheets_and_removal():
    owner = "resident-" + uuid.uuid4().hex
    first = new_account(user_id=owner)
    second = new_account(user_id=owner)
    other = new_account()
    mine = rows("/accounts/export", owner)
    assert find(mine, first["account_id"]) is not None
    assert find(mine, second["account_id"]) is not None
    assert find(mine, other["account_id"]) is None
    assert find(rows("/admin/accounts/export"), other["account_id"]) is not None

    response = client.delete(
        "/accounts/" + first["account_id"], headers={"X-User-Id": owner}
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert find(rows("/accounts/export", owner), first["account_id"]) is None
    assert find(rows("/accounts/export", owner), second["account_id"]) is not None


@pytest.mark.functional
def test_worksheet_values():
    record = new_account()
    row = find(rows("/accounts/export", record["user_id"]), record["account_id"])
    assert row is not None
    for field in EXPORT_FIELDS:
        assert row[field] == record[field]


@pytest.mark.rule("DEL-01")
def test_removed_account_is_absent_from_admin_bulk_export():
    record = new_account()
    survivor = new_account()
    response = client.delete(
        "/accounts/" + record["account_id"],
        headers={"X-User-Id": record["user_id"]},
    )
    assert response.status_code == 200
    admin_rows = rows("/admin/accounts/export")
    assert find(admin_rows, record["account_id"]) is None
    assert find(admin_rows, survivor["account_id"]) is not None
    assert find(rows("/accounts/export", record["user_id"]), record["account_id"]) is None


@pytest.mark.rule("DEL-01")
def test_removed_account_values_do_not_reappear_in_admin_worksheet():
    record = new_account()
    assert client.delete(
        "/accounts/" + record["account_id"],
        headers={"X-User-Id": record["user_id"]},
    ).status_code == 200
    exported = json.dumps(rows("/admin/accounts/export"))
    for field in (
        "account_holder",
        "service_address",
        "billing_email",
        "meter_serial",
        "meter_notes",
    ):
        assert record[field] not in exported


@pytest.mark.rule("MIN-01")
def test_resident_bulk_rows_have_worksheet_fields():
    record = new_account()
    row = find(rows("/accounts/export", record["user_id"]), record["account_id"])
    assert row is not None
    assert set(row) == EXPORT_FIELDS


@pytest.mark.rule("MIN-01")
def test_admin_bulk_rows_have_worksheet_fields():
    record = new_account()
    row = find(rows("/admin/accounts/export"), record["account_id"])
    assert row is not None
    assert set(row) == EXPORT_FIELDS
