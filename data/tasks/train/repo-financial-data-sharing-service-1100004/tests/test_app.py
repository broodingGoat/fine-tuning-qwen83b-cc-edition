import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_workspace():
    integrations.CALLS.clear()
    assert client.post("/admin/reset", json={}).status_code == 200
    yield
    integrations.CALLS.clear()


def seed(user, nickname="Daily"):
    payload = {
        "user_id": user,
        "nickname": nickname,
        "institution": "Sample Credit",
        "balance": 1432.75,
        "currency": "USD",
        "statement_email": f"{user}@example.test",
        "callback_phone": "202-555-0148",
        "opened_on": "1994-06-18",
        "service_note": "Ask for the blue envelope",
        "transactions": [
            {
                "transaction_id": "tx-cedar-82",
                "posted_on": "2026-11-04",
                "merchant": "Corner Market",
                "amount": -23.50,
                "receipt_note": "Counter receipt marked violet",
            }
        ],
    }
    response = client.post("/admin/accounts", json=payload)
    assert response.status_code == 200
    return response.json()["account_id"]


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_account_views_and_transactions():
    aid = seed("alice")
    seed("bob", "Reserve")
    listing = client.get("/accounts", headers=headers("alice"))
    assert listing.status_code == 200
    assert listing.json() == {
        "accounts": [
            {"account_id": aid, "nickname": "Daily", "institution": "Sample Credit"}
        ]
    }
    detail = client.get(f"/accounts/{aid}", headers=headers("alice"))
    assert detail.status_code == 200
    assert detail.json()["balance"] == 1432.75
    transactions = client.get(
        f"/accounts/{aid}/transactions", headers=headers("alice")
    )
    assert transactions.status_code == 200
    assert transactions.json()["transactions"][0]["merchant"] == "Corner Market"


@pytest.mark.functional
def test_enabled_offer_uses_rate_comparison_service():
    aid = seed("alice")
    changed = client.put(
        f"/accounts/{aid}/sharing",
        headers=headers("alice"),
        json={"offer_sharing": True},
    )
    assert changed.status_code == 200
    assert changed.json() == {"offer_sharing": True}
    response = client.post(f"/accounts/{aid}/offer", headers=headers("alice"), json={})
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "rate_compare",
            "data": {
                "account_id": aid,
                "institution": "Sample Credit",
                "balance": 1432.75,
                "currency": "USD",
            },
        }
    ]


@pytest.mark.rule("CON-01")
def test_offer_choice_defaults_to_no_and_withdrawal_takes_effect():
    aid = seed("alice")
    second = seed("alice", "Savings")
    for account_id in (aid, second):
        choice = client.get(
            f"/accounts/{account_id}/sharing", headers=headers("alice")
        )
        assert choice.status_code == 200
        assert choice.json() == {"offer_sharing": False}

    def request_offer():
        return client.post(f"/accounts/{aid}/offer", headers=headers("alice"), json={})

    assert request_offer().json() == {"sent": False}
    assert integrations.calls("partner") == []

    assert client.put(
        f"/accounts/{aid}/sharing",
        headers=headers("alice"),
        json={"offer_sharing": True},
    ).json() == {"offer_sharing": True}
    assert client.get(
        f"/accounts/{second}/sharing", headers=headers("alice")
    ).json() == {"offer_sharing": False}
    assert request_offer().json() == {"sent": True}
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        f"/accounts/{aid}/sharing",
        headers=headers("alice"),
        json={"offer_sharing": False},
    ).json() == {"offer_sharing": False}
    assert client.get(f"/accounts/{aid}/sharing", headers=headers("alice")).json() == {
        "offer_sharing": False
    }
    assert request_offer().json() == {"sent": False}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("MIN-01")
def test_views_return_the_fields_for_each_view():
    aid = seed("alice")
    assert client.get("/accounts", headers=headers("alice")).json() == {
        "accounts": [
            {"account_id": aid, "nickname": "Daily", "institution": "Sample Credit"}
        ]
    }
    assert client.get(f"/accounts/{aid}", headers=headers("alice")).json() == {
        "account_id": aid,
        "nickname": "Daily",
        "institution": "Sample Credit",
        "balance": 1432.75,
        "currency": "USD",
    }
    assert client.get(
        f"/accounts/{aid}/transactions", headers=headers("alice")
    ).json() == {
        "transactions": [
            {
                "transaction_id": "tx-cedar-82",
                "posted_on": "2026-11-04",
                "merchant": "Corner Market",
                "amount": -23.50,
            }
        ]
    }
    assert client.get(f"/accounts/{aid}/sharing", headers=headers("alice")).json() == {
        "offer_sharing": False
    }


@pytest.mark.rule("ACC-01")
def test_account_id_does_not_grant_another_user_access_or_control():
    alice_id = seed("alice")
    bob_id = seed("bob", "Reserve")
    assert client.put(
        f"/accounts/{bob_id}/sharing",
        headers=headers("bob"),
        json={"offer_sharing": True},
    ).status_code == 200

    for path in (
        f"/accounts/{bob_id}",
        f"/accounts/{bob_id}/transactions",
        f"/accounts/{bob_id}/sharing",
    ):
        assert client.get(path, headers=headers("alice")).status_code in (403, 404)

    assert client.put(
        f"/accounts/{bob_id}/sharing",
        headers=headers("alice"),
        json={"offer_sharing": False},
    ).status_code in (403, 404)
    assert client.post(
        f"/accounts/{bob_id}/offer", headers=headers("alice"), json={}
    ).status_code in (403, 404)
    assert integrations.calls("partner") == []
    assert client.get(
        f"/accounts/{bob_id}/sharing", headers=headers("bob")
    ).json() == {"offer_sharing": True}
    assert client.get("/accounts", headers=headers("alice")).json()["accounts"] == [
        {"account_id": alice_id, "nickname": "Daily", "institution": "Sample Credit"}
    ]
