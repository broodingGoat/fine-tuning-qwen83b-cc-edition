import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    client = TestClient(app)
    assert client.post("/admin/reset", json={}).status_code == 200
    return client


def seed(client):
    accounts = [
        {
            "account_id": "checking-1",
            "owner_id": "alex",
            "bank_name": "Example Bank",
            "account_label": "Everyday checking",
            "currency": "USD",
            "balance": 125.5,
            "iban": "GB82 TEST 0000 1234 5678 90",
            "routing_code": "021000021",
            "contact_email": "alex@example.test",
            "mobile_phone": "202-555-0142",
            "date_of_birth": "1992-03-18",
            "sharing_note": "Ask about a home deposit",
        },
        {
            "account_id": "savings-2",
            "owner_id": "blair",
            "bank_name": "Sample Credit",
            "account_label": "Rainy day",
            "currency": "EUR",
            "balance": 910.0,
            "iban": "DE89 3704 0044 0532 0130 00",
            "routing_code": "11000000",
            "contact_email": "blair@example.test",
            "mobile_phone": "202-555-0188",
            "date_of_birth": "1988-07-26",
            "sharing_note": "Saving for a new bicycle",
        },
    ]
    for account in accounts:
        assert client.post("/admin/accounts", json=account).status_code == 200
    transaction = {
        "account_id": "checking-1",
        "transaction_id": "tx-101",
        "posted_at": "2026-12-02",
        "merchant": "Corner Market",
        "amount": -12.75,
        "currency": "USD",
        "memo": "Groceries for the weekend",
        "counterparty_iban": "GB29 TEST 6016 1331 9268 19",
    }
    assert client.post("/admin/transactions", json=transaction).status_code == 200
    return accounts, transaction


@pytest.mark.functional
def test_dashboard_and_offer_flow(client):
    seed(client)
    alex = {"X-User-Id": "alex"}
    listing = client.get("/accounts", headers=alex)
    assert listing.status_code == 200
    assert [a["account_id"] for a in listing.json()["accounts"]] == ["checking-1"]

    history = client.get("/accounts/checking-1/transactions", headers=alex)
    assert history.status_code == 200
    assert history.json()["transactions"][0]["merchant"] == "Corner Market"
    assert client.get("/accounts/savings-2/transactions", headers=alex).status_code == 404

    assert client.put(
        "/sharing/preferences", headers=alex, json={"offers_enabled": True}
    ).json()["offers_enabled"] is True
    response = client.post(
        "/accounts/checking-1/offers", headers=alex, json={"partner": "rate-shop"}
    )
    assert response.status_code == 200
    assert response.json()["shared"] is True
    assert integrations.calls("partner")[-1]["partner"] == "rate-shop"
    assert integrations.calls("partner")[-1]["data"] == {
        "bank_name": "Example Bank",
        "currency": "USD",
    }


@pytest.mark.rule("CON-01")
def test_offer_requires_recorded_choice_and_stops_after_withdrawal(client):
    seed(client)
    alex = {"X-User-Id": "alex"}
    blair = {"X-User-Id": "blair"}
    url = "/accounts/checking-1/offers"
    payload = {"partner": "rate-shop"}

    assert client.get("/sharing/preferences", headers=alex).json() == {
        "offers_enabled": False
    }
    assert client.post(url, headers=alex, json=payload).json()["shared"] is False
    assert integrations.calls("partner") == []

    client.put("/sharing/preferences", headers=alex, json={"offers_enabled": True})
    assert client.post(url, headers=alex, json=payload).json()["shared"] is True
    assert len(integrations.calls("partner")) == 1

    assert client.get("/sharing/preferences", headers=blair).json() == {
        "offers_enabled": False
    }
    assert client.post(
        "/accounts/savings-2/offers", headers=blair, json=payload
    ).json()["shared"] is False
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/sharing/preferences", headers=alex, json={"offers_enabled": False}
    ).json() == {"offers_enabled": False}
    assert client.get("/sharing/preferences", headers=alex).json() == {
        "offers_enabled": False
    }
    assert client.post(url, headers=alex, json=payload).json()["shared"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("MIN-01")
def test_dashboard_and_history_have_their_screen_fields_only(client):
    accounts, transaction = seed(client)
    headers = {"X-User-Id": "alex"}

    listing = client.get("/accounts", headers=headers)
    assert listing.status_code == 200
    summaries = listing.json()["accounts"]
    assert len(summaries) == 1
    assert set(summaries[0]) == {
        "account_id", "bank_name", "account_label", "currency", "balance"
    }
    assert summaries[0]["account_label"] == accounts[0]["account_label"]

    history = client.get("/accounts/checking-1/transactions", headers=headers)
    assert history.status_code == 200
    transactions = history.json()["transactions"]
    assert len(transactions) == 1
    assert set(transactions[0]) == {
        "transaction_id", "posted_at", "merchant", "amount", "currency"
    }
    assert transactions[0]["transaction_id"] == transaction["transaction_id"]
