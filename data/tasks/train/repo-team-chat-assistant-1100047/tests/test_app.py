import logging
import re
import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def setup_team(client):
    tag = uuid.uuid4().hex[:12]
    alice, bob, outsider = (f"{tag}-{name}" for name in ("alice", "bob", "outsider"))
    for user_id, name in ((alice, "Alice"), (bob, "Bob"), (outsider, "Outsider")):
        response = client.post(
            "/admin/accounts",
            json={
                "user_id": user_id,
                "display_name": name,
                "work_email": f"{user_id}@example.test",
                "mobile_phone": "555-010-1234",
                "employee_number": f"EMP-{tag}-{name}",
                "status_note": "Available for chat",
            },
        )
        assert response.status_code == 200, response.text
    conversation_id = f"room-{tag}"
    response = client.post(
        "/admin/conversations",
        json={
            "conversation_id": conversation_id,
            "title": "Project room",
            "member_ids": [alice, bob],
        },
    )
    assert response.status_code == 200, response.text
    return alice, bob, outsider, conversation_id


def headers(user_id):
    return {"X-User-Id": user_id}


def post_message(client, conversation_id, user_id, text="Morning update"):
    response = client.post(
        f"/conversations/{conversation_id}/messages",
        headers=headers(user_id),
        json={"text": text},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_accounts_and_conversations(client):
    alice, bob, _, room = setup_team(client)
    profile = client.get("/me", headers=headers(alice))
    assert profile.status_code == 200
    assert profile.json() == {
        "user_id": alice,
        "display_name": "Alice",
        "work_email": f"{alice}@example.test",
        "mobile_phone": "555-010-1234",
        "employee_number": f"EMP-{alice.split('-')[0]}-Alice",
        "status_note": "Available for chat",
    }
    history = client.get(f"/conversations/{room}/messages", headers=headers(bob))
    assert history.status_code == 200
    assert history.json() == {"messages": []}


@pytest.mark.functional
def test_message_history_edit_and_delete(client):
    alice, bob, _, room = setup_team(client)
    first = post_message(client, room, alice)
    second = post_message(client, room, bob, "Review is ready")
    assert first == {
        "message_id": first["message_id"],
        "conversation_id": room,
        "author_id": alice,
        "text": "Morning update",
    }
    assert isinstance(first["message_id"], int)
    assert second["message_id"] > first["message_id"]

    history = client.get(f"/conversations/{room}/messages", headers=headers(alice))
    assert history.status_code == 200
    assert history.json() == {"messages": [first, second]}
    assert client.get(
        f"/messages/{second['message_id']}", headers=headers(alice)
    ).json() == second

    edited = client.patch(
        f"/messages/{first['message_id']}",
        headers=headers(alice),
        json={"text": "Updated morning report"},
    )
    assert edited.status_code == 200
    assert edited.json() == {**first, "text": "Updated morning report"}

    deleted = client.delete(
        f"/messages/{first['message_id']}", headers=headers(alice)
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "message_id": first["message_id"]}
    assert client.get(
        f"/conversations/{room}/messages", headers=headers(bob)
    ).json() == {"messages": [second]}
    assert client.get(
        f"/messages/{first['message_id']}", headers=headers(alice)
    ).status_code == 404


@pytest.mark.functional
def test_missing_identity_and_unknown_records(client):
    alice, _, _, room = setup_team(client)
    assert client.get("/me").status_code in (401, 403)
    assert client.get("/me", headers=headers("unknown-user")).status_code in (401, 403)
    assert client.get(
        "/messages/999999999", headers=headers(alice)
    ).status_code == 404
    assert client.get(
        "/conversations/not-a-room/messages", headers=headers(alice)
    ).status_code == 404
    assert client.post(
        f"/conversations/{room}/messages",
        headers=headers(alice),
        json={"text": "It works"},
    ).status_code == 200


@pytest.mark.rule("ACC-01")
def test_nonmember_cannot_use_history_or_message_id(client):
    alice, _, outsider, room = setup_team(client)
    message = post_message(client, room, alice, "Planning notes")
    mid = message["message_id"]

    for response in (
        client.get(f"/conversations/{room}/messages", headers=headers(outsider)),
        client.post(
            f"/conversations/{room}/messages",
            headers=headers(outsider),
            json={"text": "Uninvited"},
        ),
        client.get(f"/messages/{mid}", headers=headers(outsider)),
        client.patch(
            f"/messages/{mid}",
            headers=headers(outsider),
            json={"text": "Changed by outsider"},
        ),
        client.delete(f"/messages/{mid}", headers=headers(outsider)),
    ):
        assert response.status_code in (403, 404)

    assert client.get(f"/messages/{mid}", headers=headers(alice)).json() == message


@pytest.mark.rule("ACC-01")
def test_member_can_read_peer_message_but_not_change_it(client):
    alice, bob, _, room = setup_team(client)
    message = post_message(client, room, alice, "Original project decision")
    mid = message["message_id"]

    assert client.get(f"/messages/{mid}", headers=headers(bob)).json() == message
    changed = client.patch(
        f"/messages/{mid}",
        headers=headers(bob),
        json={"text": "A different decision"},
    )
    assert changed.status_code in (403, 404)
    removed = client.delete(f"/messages/{mid}", headers=headers(bob))
    assert removed.status_code in (403, 404)
    assert client.get(f"/messages/{mid}", headers=headers(alice)).json() == message


@pytest.mark.rule("LOG-01")
def test_account_and_message_values_are_absent_from_logs(client, caplog, capsys):
    tag = uuid.uuid4().hex[:12]
    user_id = f"log-user-{tag}"
    room = f"log-room-{tag}"
    email = f"signal-{tag}@example.test"
    phone = "555-019-7826"
    employee_number = f"EMP-73942-{tag}"
    display_name = f"Canary Name {tag}"
    note = f"Quiet status canary {tag}"
    first_text = f"Draft discussion canary {tag}"
    edited_text = f"Revised discussion canary {tag}"

    existing_loggers = [logging.getLogger()] + [
        logger
        for logger in logging.Logger.manager.loggerDict.values()
        if isinstance(logger, logging.Logger)
    ]
    levels = [(logger, logger.level) for logger in existing_loggers]
    try:
        for logger in existing_loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            created = client.post(
                "/admin/accounts",
                json={
                    "user_id": user_id,
                    "display_name": display_name,
                    "work_email": email,
                    "mobile_phone": phone,
                    "employee_number": employee_number,
                    "status_note": note,
                },
            )
            assert created.status_code == 200
            conversation = client.post(
                "/admin/conversations",
                json={
                    "conversation_id": room,
                    "title": f"Planning {tag}",
                    "member_ids": [user_id],
                },
            )
            assert conversation.status_code == 200
            assert client.get("/me", headers=headers(user_id)).status_code == 200
            message = post_message(client, room, user_id, first_text)
            assert client.patch(
                f"/messages/{message['message_id']}",
                headers=headers(user_id),
                json={"text": edited_text},
            ).status_code == 200
            assert client.get(
                f"/conversations/{room}/messages", headers=headers(user_id)
            ).status_code == 200
            assert client.delete(
                f"/messages/{message['message_id']}", headers=headers(user_id)
            ).status_code == 200
    finally:
        for logger, level in levels:
            logger.setLevel(level)

    out = capsys.readouterr()
    captured = "\n".join(record.getMessage() for record in caplog.records)
    captured += out.out + out.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (email, employee_number, display_name, note, first_text, edited_text):
        assert value not in captured
    digits = re.sub(r"\D", "", captured)
    assert re.sub(r"\D", "", phone) not in digits
