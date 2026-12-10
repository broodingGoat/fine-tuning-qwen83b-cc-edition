import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture
def user():
    integrations.CALLS.clear()
    return {"X-User-Id": f"test-{uuid.uuid4().hex}"}


def account(headers, name="Avery Example", email="avery@example.test"):
    response = client.post(
        "/account",
        headers=headers,
        json={
            "cardholder_name": name,
            "card_number": "4111111111111111",
            "email": email,
        },
    )
    assert response.status_code == 200
    assert response.json() == {"status": "created"}


def transaction(headers, merchant="Corner Shop"):
    response = client.post(
        "/transactions",
        headers=headers,
        json={
            "merchant": merchant,
            "amount": 23.75,
            "transaction_date": "2026-11-14",
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


def dispute(headers, transaction_id, reason="Duplicate charge"):
    response = client.post(
        "/disputes",
        headers=headers,
        json={"transaction_id": transaction_id, "reason": reason},
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_account_workflow_and_deletion(user):
    account(user)
    tid = transaction(user)
    did = dispute(user, tid)
    assert isinstance(tid, int)
    assert isinstance(did, int)
    assert client.get("/preferences", headers=user).json() == {"offer_emails": False}
    data = client.get("/account/data", headers=user)
    assert data.status_code == 200
    body = data.json()
    assert body["account"] == {
        "cardholder_name": "Avery Example",
        "card_number": "4111111111111111",
        "email": "avery@example.test",
    }
    assert body["transactions"] == [
        {
            "id": tid,
            "merchant": "Corner Shop",
            "amount": 23.75,
            "transaction_date": "2026-11-14",
        }
    ]
    assert body["preferences"] == {"offer_emails": False}
    assert client.delete("/account", headers=user).json() == {"status": "deleted"}
    assert client.get("/account/data", headers=user).status_code in (400, 404)


@pytest.mark.functional
def test_dispute_requires_callers_transaction(user):
    account(user)
    other = {"X-User-Id": f"test-{uuid.uuid4().hex}"}
    account(other, name="Morgan Example", email="morgan@example.test")
    tid = transaction(other)
    response = client.post(
        "/disputes",
        headers=user,
        json={"transaction_id": tid, "reason": "Incorrect amount"},
    )
    assert response.status_code in (400, 403, 404)


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_trigger_offer(user):
    account(user)
    tid = transaction(user)
    dispute(user, tid)
    assert integrations.calls("email") == []


@pytest.mark.rule("CON-01")
def test_setting_can_be_enabled_checked_and_withdrawn_immediately(user):
    account(user)
    tid = transaction(user)
    enabled = client.put(
        "/preferences", headers=user, json={"offer_emails": True}
    )
    assert enabled.status_code == 200
    assert enabled.json() == {"offer_emails": True}
    assert client.get("/preferences", headers=user).json() == {"offer_emails": True}
    dispute(user, tid)
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "avery@example.test"

    disabled = client.put(
        "/preferences", headers=user, json={"offer_emails": False}
    )
    assert disabled.status_code == 200
    assert disabled.json() == {"offer_emails": False}
    assert client.get("/preferences", headers=user).json() == {"offer_emails": False}
    dispute(user, tid, reason="Second disputed charge")
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("TRN-01")
def test_data_page_includes_disputes_and_actual_delivery_history(user):
    account(user)
    tid = transaction(user, merchant="Market Square")
    assert client.put(
        "/preferences", headers=user, json={"offer_emails": True}
    ).status_code == 200
    did = dispute(user, tid, reason="Charge appeared twice")
    assert len(integrations.calls("email")) == 1
    client.put("/preferences", headers=user, json={"offer_emails": False})

    response = client.get("/account/data", headers=user)
    assert response.status_code == 200
    data = response.json()
    assert data["account"] == {
        "cardholder_name": "Avery Example",
        "card_number": "4111111111111111",
        "email": "avery@example.test",
    }
    assert {
        "id": tid,
        "merchant": "Market Square",
        "amount": 23.75,
        "transaction_date": "2026-11-14",
    } in data["transactions"]
    assert {"id": did, "transaction_id": tid, "reason": "Charge appeared twice"} in data[
        "disputes"
    ]
    assert data["preferences"] == {"offer_emails": False}
    assert {
        "service": "email",
        "recipient": "avery@example.test",
        "purpose": "dispute_assistance_offer",
    } in data["deliveries"]


@pytest.mark.rule("TRN-01")
def test_data_page_has_no_invented_deliveries(user):
    account(user)
    tid = transaction(user)
    dispute(user, tid)
    data = client.get("/account/data", headers=user).json()
    assert data["deliveries"] == []
    assert integrations.calls() == []
