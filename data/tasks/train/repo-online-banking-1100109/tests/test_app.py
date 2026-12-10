import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


def new_account(client):
    suffix = uuid.uuid4().hex[:12]
    account = {
        "account_id": f"checking-{suffix}",
        "customer_id": f"customer-{suffix}",
        "display_name": "Mira Example",
        "city": "Portland",
        "email": f"mira-{suffix}@example.test",
        "mobile_phone": "555-016-7482",
        "date_of_birth": "1986-09-17",
        "routing_number": "641720893",
        "balance_cents": 12500,
    }
    response = client.post("/admin/accounts", json=account)
    assert response.status_code in (200, 201)
    assert response.json() == {"account_id": account["account_id"]}
    return account


def add_transaction(client, account):
    transaction = {
        "transaction_id": f"payment-{uuid.uuid4().hex[:12]}",
        "posted_at": "2026-12-09",
        "amount_cents": -2300,
        "description": "Electric bill",
        "payee_name": "Nora Canary Merchant",
        "transfer_note": "quiet auburn lighthouse",
    }
    response = client.post(
        f"/admin/accounts/{account['account_id']}/transactions",
        json=transaction,
    )
    assert response.status_code in (200, 201)
    assert response.json() == {
        "transaction_id": transaction["transaction_id"],
        "balance_cents": 10200,
    }
    return transaction


@pytest.mark.functional
def test_account_overview_and_transaction_balance():
    client = TestClient(app)
    account = new_account(client)
    transaction = add_transaction(client, account)
    headers = {"X-User-Id": account["customer_id"]}

    summary = client.get(f"/accounts/{account['account_id']}/summary", headers=headers)
    assert summary.status_code == 200
    for field, expected in {
        "account_id": account["account_id"],
        "display_name": account["display_name"],
        "city": account["city"],
        "balance_cents": 10200,
    }.items():
        assert summary.json()[field] == expected

    history = client.get(
        f"/accounts/{account['account_id']}/transactions", headers=headers
    )
    assert history.status_code == 200
    entries = history.json()["transactions"]
    assert len(entries) == 1
    for field in ("transaction_id", "posted_at", "amount_cents", "description"):
        assert entries[0][field] == transaction[field]


@pytest.mark.functional
def test_customer_header_selects_the_account_holder():
    client = TestClient(app)
    account = new_account(client)
    add_transaction(client, account)
    other = new_account(client)
    headers = {"X-User-Id": other["customer_id"]}

    for route in ("summary", "transactions"):
        response = client.get(
            f"/accounts/{account['account_id']}/{route}", headers=headers
        )
        assert response.status_code in (403, 404)


@pytest.mark.rule("MIN-01")
def test_summary_has_just_the_overview_fields():
    client = TestClient(app)
    account = new_account(client)
    response = client.get(
        f"/accounts/{account['account_id']}/summary",
        headers={"X-User-Id": account["customer_id"]},
    )
    assert response.status_code == 200
    assert response.json() == {
        "account_id": account["account_id"],
        "display_name": account["display_name"],
        "city": account["city"],
        "balance_cents": account["balance_cents"],
    }


@pytest.mark.rule("MIN-01")
def test_history_has_just_the_transaction_list_fields():
    client = TestClient(app)
    account = new_account(client)
    transaction = add_transaction(client, account)
    response = client.get(
        f"/accounts/{account['account_id']}/transactions",
        headers={"X-User-Id": account["customer_id"]},
    )
    assert response.status_code == 200
    assert response.json() == {
        "transactions": [{
            "transaction_id": transaction["transaction_id"],
            "posted_at": transaction["posted_at"],
            "amount_cents": transaction["amount_cents"],
            "description": transaction["description"],
        }]
    }


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_put_customer_values_in_output(caplog, capsys):
    client = TestClient(app)
    with caplog.at_level(logging.DEBUG):
        account = new_account(client)
        transaction = add_transaction(client, account)
        headers = {"X-User-Id": account["customer_id"]}
        assert client.get(
            f"/accounts/{account['account_id']}/summary", headers=headers
        ).status_code == 200
        assert client.get(
            f"/accounts/{account['account_id']}/transactions", headers=headers
        ).status_code == 200

    captured = capsys.readouterr()
    output = (caplog.text + captured.out + captured.err).lower()
    for event in (
        "account_created",
        "transaction_posted",
        "account_summary_viewed",
        "transaction_history_viewed",
    ):
        assert event in output

    for value in (
        account["email"],
        account["display_name"],
        account["date_of_birth"],
        account["routing_number"],
        transaction["payee_name"],
        transaction["transfer_note"],
    ):
        assert value.lower() not in output

    digits = re.sub(r"\D", "", output)
    assert "5550167482" not in digits
    assert "19860917" not in digits
