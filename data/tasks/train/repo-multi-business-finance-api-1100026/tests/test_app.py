import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def seed(client, user=None, **changes):
    user = user or f"user-{uuid.uuid4().hex}"
    data = {
        "user_id": user,
        "business_name": "Example Bicycle Works",
        "city": "Portland",
        "display_label": "Operating",
        "opening_balance_cents": 10000,
        "settlement_email": f"settle-{uuid.uuid4().hex}@example.test",
        "accounts_payable_phone": "202-555-0187",
        "tax_registration_code": f"TAX-{uuid.uuid4().hex}",
        "internal_notes": f"Accounting note {uuid.uuid4().hex}",
    }
    data.update(changes)
    response = client.post("/admin/accounts", json=data)
    assert response.status_code in (200, 201), response.text
    return response.json()["account_id"], data


def add_transaction(client, account_id, amount=2500, category="sales", merchant_note="Terminal batch"):
    response = client.post(
        f"/admin/accounts/{account_id}/transactions",
        json={"amount_cents": amount, "category": category, "merchant_note": merchant_note},
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["transaction_id"]


@pytest.mark.functional
def test_balance_summary_and_transaction(client):
    account_id, data = seed(client)
    credit = add_transaction(client, account_id, 2500, "sales")
    add_transaction(client, account_id, -700, "supplies")
    headers = {"X-User-Id": data["user_id"]}

    account = client.get(f"/accounts/{account_id}", headers=headers)
    assert account.status_code == 200
    assert {
        "account_id": account_id,
        "business_name": data["business_name"],
        "city": data["city"],
        "display_label": "Operating",
        "balance_cents": 11800,
    }.items() <= account.json().items()

    summary = client.get(f"/accounts/{account_id}/summary", headers=headers)
    assert summary.status_code == 200
    assert {
        "account_id": account_id,
        "balance_cents": 11800,
        "transaction_count": 2,
        "credits_cents": 2500,
        "debits_cents": 700,
    }.items() <= summary.json().items()

    txn = client.get(f"/transactions/{credit}", headers=headers)
    assert txn.status_code == 200
    assert {
        "transaction_id": credit,
        "account_id": account_id,
        "amount_cents": 2500,
        "category": "sales",
    }.items() <= txn.json().items()


@pytest.mark.functional
def test_rename_and_independent_accounts(client):
    owner = f"owner-{uuid.uuid4().hex}"
    first, _ = seed(client, user=owner)
    second, _ = seed(client, user=owner, business_name="Example Bakery", opening_balance_cents=4200)
    headers = {"X-User-Id": owner}
    response = client.patch(f"/accounts/{first}/label", headers=headers, json={"display_label": "Daily receipts"})
    assert response.status_code == 200
    assert response.json()["display_label"] == "Daily receipts"
    assert client.get(f"/accounts/{first}", headers=headers).json()["display_label"] == "Daily receipts"
    other = client.get(f"/accounts/{second}", headers=headers)
    assert other.status_code == 200
    assert other.json()["balance_cents"] == 4200
    assert other.json()["display_label"] == "Operating"


@pytest.mark.rule("ACC-01")
def test_account_ids_and_transaction_ids_are_owner_scoped(client):
    owner = f"owner-{uuid.uuid4().hex}"
    stranger = f"stranger-{uuid.uuid4().hex}"
    account_id, _ = seed(client, user=owner)
    transaction_id = add_transaction(client, account_id, 9876, "private-category")
    headers = {"X-User-Id": stranger}

    for path in (
        f"/accounts/{account_id}",
        f"/accounts/{account_id}/summary",
        f"/transactions/{transaction_id}",
    ):
        response = client.get(path, headers=headers)
        assert response.status_code in (401, 403, 404)
        assert "private-category" not in response.text
        assert "9876" not in response.text

    response = client.patch(
        f"/accounts/{account_id}/label",
        headers=headers,
        json={"display_label": "Stranger changed it"},
    )
    assert response.status_code in (401, 403, 404)
    own_view = client.get(f"/accounts/{account_id}", headers={"X-User-Id": owner})
    assert own_view.status_code == 200
    assert own_view.json()["display_label"] == "Operating"


@pytest.mark.rule("MIN-01")
def test_customer_views_contain_only_their_display_fields(client):
    marker = uuid.uuid4().hex
    account_id, data = seed(
        client,
        business_name="Example Canvas Studio",
        city="Austin",
        settlement_email=f"settlement-{marker}@example.test",
        accounts_payable_phone=f"202-555-{marker[:4]}",
        tax_registration_code=f"REG-{marker}",
        internal_notes=f"Internal reconciliation {marker}",
    )
    transaction_id = add_transaction(
        client, account_id, 1234, "equipment", merchant_note=f"Merchant reconciliation {marker}"
    )
    headers = {"X-User-Id": data["user_id"]}
    expected = (
        (f"/accounts/{account_id}", {"account_id", "business_name", "city", "display_label", "balance_cents"}),
        (
            f"/accounts/{account_id}/summary",
            {"account_id", "balance_cents", "transaction_count", "credits_cents", "debits_cents"},
        ),
        (f"/transactions/{transaction_id}", {"transaction_id", "account_id", "amount_cents", "category"}),
    )
    for path, fields in expected:
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        assert set(response.json()) == fields
        assert marker not in response.text
    renamed = client.patch(
        f"/accounts/{account_id}/label", headers=headers, json={"display_label": "New label"}
    )
    assert renamed.status_code == 200
    assert set(renamed.json()) == {"account_id", "display_label"}
    assert marker not in renamed.text
