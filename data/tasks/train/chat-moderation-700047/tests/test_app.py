import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": f"u-{uuid.uuid4().hex}"}


def create(headers, username):
    response = client.post("/account", headers=headers, json={"username": username})
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_account_and_queue_lifecycle():
    headers = identity()
    user = create(headers, "queue_operator_47")
    assert user == {"user_id": headers["X-User-Id"], "username": "queue_operator_47"}
    assert client.get("/account", headers=headers).json() == user

    submission = client.post(
        "/messages",
        headers=headers,
        json={"ip": "198.51.100.47", "message_text": "Please review this chat message."},
    )
    assert submission.status_code == 200
    message = submission.json()
    assert message["message_id"]
    assert message["status"] == "pending"

    accounts = client.get("/admin/accounts").json()["accounts"]
    assert user in accounts
    queue = client.get("/admin/queue").json()["messages"]
    assert {
        "message_id": message["message_id"],
        "user_id": user["user_id"],
        "username": user["username"],
        "ip": "198.51.100.47",
        "message_text": "Please review this chat message.",
        "status": "pending",
    } in queue

    deleted = client.delete("/account", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "removed_messages": 1}
    assert client.get("/account", headers=headers).status_code == 404
    assert user not in client.get("/admin/accounts").json()["accounts"]
    assert not any(
        item["message_id"] == message["message_id"]
        for item in client.get("/admin/queue").json()["messages"]
    )


@pytest.mark.functional
def test_missing_account_and_empty_deletion():
    missing = identity()
    assert client.get("/account", headers=missing).status_code == 404
    assert client.post(
        "/messages", headers=missing, json={"ip": "203.0.113.47", "message_text": "Hello"}
    ).status_code == 404

    headers = identity()
    create(headers, "quiet_account_47")
    response = client.delete("/account", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True, "removed_messages": 0}


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_chat_details(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    headers = identity()
    username = f"canary_username_{uuid.uuid4().hex}"
    ip = "192.0.2.147"
    email = "queue-canary-47@example.test"
    phone = "202-555-0147"
    note = f"Moderator note: contact {email} or {phone}."
    create(headers, username)
    response = client.post(
        "/messages", headers=headers, json={"ip": ip, "message_text": note}
    )
    assert response.status_code == 200
    assert client.delete("/account", headers=headers).status_code == 200

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (username, ip, email, phone, note):
        assert value not in output


@pytest.mark.rule("PUR-01")
def test_deletion_analytics_receives_throughput_not_chat_details():
    headers = identity()
    username = f"analytics_canary_{uuid.uuid4().hex}"
    ip = "203.0.113.147"
    email = "analytics-canary-47@example.test"
    phone = "303-555-0147"
    message_text = f"Check the chat from {email}; callback {phone}."
    create(headers, username)
    assert client.post(
        "/messages",
        headers=headers,
        json={"ip": ip, "message_text": message_text},
    ).status_code == 200

    assert client.delete("/account", headers=headers).json()["removed_messages"] == 1
    calls = integrations.calls("analytics")
    assert any(
        call["event"] == "account_deleted"
        and call["properties"]["removed_messages"] == 1
        for call in calls
    )
    for call in integrations.CALLS:
        payload = integrations.flat(call)
        for value in (username, ip, email, phone, message_text):
            assert value not in payload
