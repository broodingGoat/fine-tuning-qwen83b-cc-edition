import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def setup():
    client = TestClient(app)
    tag = uuid.uuid4().hex[:12]
    people = []
    for n in (1, 2):
        user_id = f"bank-user-{tag}-{n}"
        account_id = f"checking-{tag}-{n}"
        message_id = f"conversation-{tag}-{n}"
        customer = {
            "user_id": user_id,
            "full_name": f"Example Customer {tag} {n}",
            "email": f"customer{n}-{tag}@example.test",
            "mobile_phone": f"202-555-01{n:02d}",
            "birth_date": f"198{n}-04-17",
            "mailing_address": f"{n} Example Quay, Sample City",
            "branch_city": f"Branch City {n}",
        }
        account = {
            "account_id": account_id,
            "user_id": user_id,
            "account_label": f"Everyday checking {n}",
            "available_balance": 125.50 + n,
            "routing_number": f"0210000{n:02d}",
            "statement_delivery_address": f"{n} Statement Lane, Sample City",
        }
        message = {
            "message_id": message_id,
            "user_id": user_id,
            "account_id": account_id,
            "subject": f"Card question {n}",
            "message_text": f"Please check my card ending in 40{n:02d}.",
            "internal_agent_note": f"Agent follow-up note {tag} {n}",
        }
        for path, data, key in (
            ("/admin/customers", customer, "user_id"),
            ("/admin/accounts", account, "account_id"),
            ("/admin/messages", message, "message_id"),
        ):
            response = client.post(path, json=data)
            assert response.status_code == 200, response.text
            assert response.json()[key] == data[key]
        people.append((customer, account, message))
    return client, people


@pytest.mark.functional
def test_customer_views_and_opens_message(setup):
    client, people = setup
    customer, account, message = people[0]
    headers = {"X-User-Id": customer["user_id"]}

    profile = client.get("/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["full_name"] == customer["full_name"]
    assert profile.json()["branch_city"] == customer["branch_city"]

    balance = client.get(f"/accounts/{account['account_id']}", headers=headers)
    assert balance.status_code == 200
    assert balance.json()["account_id"] == account["account_id"]
    assert balance.json()["available_balance"] == account["available_balance"]

    existing = client.get(f"/messages/{message['message_id']}", headers=headers)
    assert existing.status_code == 200
    assert existing.json()["message_text"] == message["message_text"]

    opened = client.post(
        "/messages",
        headers=headers,
        json={
            "account_id": account["account_id"],
            "subject": "New debit card",
            "message_text": "Can I request a replacement?",
        },
    )
    assert opened.status_code == 200, opened.text
    new_id = opened.json()["message_id"]
    new_message = client.get(f"/messages/{new_id}", headers=headers)
    assert new_message.status_code == 200
    assert new_message.json()["account_id"] == account["account_id"]
    assert new_message.json()["subject"] == "New debit card"
    assert new_message.json()["message_text"] == "Can I request a replacement?"


@pytest.mark.rule("ACC-01")
def test_record_ids_do_not_cross_customer_boundaries(setup):
    client, people = setup
    first_customer, _, _ = people[0]
    _, other_account, other_message = people[1]
    headers = {"X-User-Id": first_customer["user_id"]}

    account_response = client.get(
        f"/accounts/{other_account['account_id']}", headers=headers
    )
    assert account_response.status_code in (403, 404)
    assert other_account["statement_delivery_address"] not in account_response.text
    assert other_account["available_balance"] != account_response.json().get(
        "available_balance"
    )

    message_response = client.get(
        f"/messages/{other_message['message_id']}", headers=headers
    )
    assert message_response.status_code in (403, 404)
    assert other_message["message_text"] not in message_response.text
    assert other_message["internal_agent_note"] not in message_response.text

    creation = client.post(
        "/messages",
        headers=headers,
        json={
            "account_id": other_account["account_id"],
            "subject": "Question about this account",
            "message_text": "Please help.",
        },
    )
    assert creation.status_code in (400, 403, 404)


@pytest.mark.rule("MIN-01")
def test_customer_views_have_the_fields_for_each_view(setup):
    client, people = setup
    customer, account, message = people[0]
    headers = {"X-User-Id": customer["user_id"]}

    profile = client.get("/profile", headers=headers)
    balance = client.get(f"/accounts/{account['account_id']}", headers=headers)
    conversation = client.get(f"/messages/{message['message_id']}", headers=headers)
    assert all(r.status_code == 200 for r in (profile, balance, conversation))

    for value in (
        customer["email"],
        customer["mobile_phone"],
        customer["birth_date"],
        customer["mailing_address"],
    ):
        assert value not in profile.text
    for value in (
        account["routing_number"],
        account["statement_delivery_address"],
        customer["email"],
        customer["mobile_phone"],
    ):
        assert value not in balance.text
    assert message["internal_agent_note"] not in conversation.text
    assert customer["email"] not in conversation.text
    assert account["routing_number"] not in conversation.text

    assert {"full_name", "branch_city"} <= profile.json().keys()
    assert {"account_id", "account_label", "available_balance"} <= balance.json().keys()
    assert {"message_id", "account_id", "subject", "message_text"} <= conversation.json().keys()
