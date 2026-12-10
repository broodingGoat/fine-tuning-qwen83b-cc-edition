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
def make_account():
    def create(user="customer-a"):
        account_id = "acct-" + uuid.uuid4().hex
        payload = {
            "account_id": account_id,
            "user_id": user,
            "holder_full_name": "Taylor Example",
            "contact_email": "taylor@example.test",
            "sms_phone": "202-555-0148",
            "date_of_birth": "1987-04-19",
            "statement_address": "18 Fictional Quay",
            "statement_city": "Sampleton",
            "routing_number": "000123456",
            "balance_cents": 75250,
            "currency": "USD",
            "transactions": [
                {
                    "transaction_id": "txn-" + uuid.uuid4().hex,
                    "posted_on": "2026-12-01",
                    "merchant": "Corner Cafe",
                    "amount_cents": -825,
                    "payment_note": "Meeting after the train",
                    "payee_iban": "GB00 TEST 0000 1234 5678 90",
                }
            ],
        }
        response = client.post("/admin/accounts", json=payload)
        assert response.status_code == 200
        assert response.json() == {"account_id": account_id}
        return payload

    return create


def headers(user="customer-a"):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_dashboard_and_transactions(make_account):
    account = make_account()
    aid = account["account_id"]

    overview = client.get(f"/accounts/{aid}/overview", headers=headers())
    assert overview.status_code == 200
    assert overview.json()["balance_cents"] == 75250
    assert overview.json()["holder_full_name"] == "Taylor Example"

    history = client.get(f"/accounts/{aid}/transactions", headers=headers())
    assert history.status_code == 200
    assert history.json()["transactions"][0]["merchant"] == "Corner Cafe"
    assert history.json()["transactions"][0]["amount_cents"] == -825


@pytest.mark.functional
def test_enabled_offer_request(make_account):
    account = make_account()
    aid = account["account_id"]
    choice = client.get(f"/accounts/{aid}/offer-choice", headers=headers())
    assert choice.status_code == 200
    assert choice.json() == {"account_id": aid, "offers_enabled": False}

    changed = client.put(
        f"/accounts/{aid}/offer-choice",
        headers=headers(),
        json={"offers_enabled": True},
    )
    assert changed.status_code == 200
    assert changed.json() == {"account_id": aid, "offers_enabled": True}

    request = client.post(f"/accounts/{aid}/offer-request", headers=headers(), json={})
    assert request.status_code == 200
    assert request.json() == {"account_id": aid, "sent": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "rate_offers",
            "data": {
                "account_id": aid,
                "statement_city": "Sampleton",
                "balance_cents": 75250,
            },
        }
    ]


@pytest.mark.rule("ACC-01")
def test_other_customer_cannot_use_account_routes(make_account):
    account = make_account("customer-a")
    aid = account["account_id"]
    other = headers("customer-b")

    for path in ("overview", "transactions", "offer-choice"):
        response = client.get(f"/accounts/{aid}/{path}", headers=other)
        assert 400 <= response.status_code < 500, path
        assert "Taylor Example" not in response.text
        assert "Corner Cafe" not in response.text

    response = client.put(
        f"/accounts/{aid}/offer-choice",
        headers=other,
        json={"offers_enabled": True},
    )
    assert 400 <= response.status_code < 500
    response = client.post(
        f"/accounts/{aid}/offer-request", headers=other, json={}
    )
    assert 400 <= response.status_code < 500
    assert integrations.calls("partner") == []
    assert client.get(
        f"/accounts/{aid}/offer-choice", headers=headers("customer-a")
    ).json()["offers_enabled"] is False


@pytest.mark.rule("CON-01")
def test_offer_choice_defaults_off_and_withdrawal_takes_effect(make_account):
    aid = make_account()["account_id"]
    url = f"/accounts/{aid}/offer-request"
    choice_url = f"/accounts/{aid}/offer-choice"

    initial = client.post(url, headers=headers(), json={})
    assert initial.status_code == 200
    assert initial.json()["sent"] is False
    assert integrations.calls("partner") == []

    assert client.put(
        choice_url, headers=headers(), json={"offers_enabled": True}
    ).json()["offers_enabled"] is True
    assert client.post(url, headers=headers(), json={}).json()["sent"] is True
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        choice_url, headers=headers(), json={"offers_enabled": False}
    ).json()["offers_enabled"] is False
    assert client.get(
        choice_url, headers=headers()
    ).json()["offers_enabled"] is False
    assert client.post(url, headers=headers(), json={}).json()["sent"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("MIN-01")
def test_dashboard_returns_only_screen_fields(make_account):
    account = make_account()
    aid = account["account_id"]

    overview = client.get(f"/accounts/{aid}/overview", headers=headers())
    assert overview.status_code == 200
    assert overview.json() == {
        "account_id": aid,
        "holder_full_name": account["holder_full_name"],
        "statement_city": account["statement_city"],
        "balance_cents": account["balance_cents"],
        "currency": account["currency"],
    }

    history = client.get(f"/accounts/{aid}/transactions", headers=headers())
    assert history.status_code == 200
    assert history.json() == {
        "account_id": aid,
        "transactions": [
            {
                "transaction_id": account["transactions"][0]["transaction_id"],
                "posted_on": "2026-12-01",
                "merchant": "Corner Cafe",
                "amount_cents": -825,
            }
        ],
    }
