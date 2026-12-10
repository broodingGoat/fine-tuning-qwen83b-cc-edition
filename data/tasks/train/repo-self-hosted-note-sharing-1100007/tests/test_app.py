import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app)


def unique_username(prefix):
    return f"{prefix}-{uuid.uuid4().hex}@example.test"


def create_user(client, username, password):
    response = client.post("/admin/users", json={"username": username, "password": password})
    assert response.status_code == 200
    return response.json()["user_id"]


@pytest.mark.functional
def test_device_session_lifecycle(client):
    username = unique_username("writer")
    password = "Canvas!483"
    user_id = create_user(client, username, password)
    other_id = create_user(client, unique_username("other"), "Different!672")

    signed_in = client.post(
        "/sessions",
        json={"username": username, "password": password, "device_name": "Kitchen laptop"},
    )
    assert signed_in.status_code == 200
    session = signed_in.json()
    assert session["user_id"] == user_id
    assert session["device_name"] == "Kitchen laptop"
    assert session["session_id"]

    listed = client.get("/sessions", headers={"X-User-Id": str(user_id)})
    assert listed.status_code == 200
    assert {"session_id": session["session_id"], "device_name": "Kitchen laptop"} in listed.json()["sessions"]

    others = client.get("/sessions", headers={"X-User-Id": str(other_id)})
    assert others.status_code == 200
    assert all(item["session_id"] != session["session_id"] for item in others.json()["sessions"])

    revoked = client.delete(
        f"/sessions/{session['session_id']}", headers={"X-User-Id": str(user_id)}
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": True}
    remaining = client.get("/sessions", headers={"X-User-Id": str(user_id)})
    assert all(item["session_id"] != session["session_id"] for item in remaining.json()["sessions"])


@pytest.mark.rule("ERR-01")
def test_sign_in_failures_do_not_identify_accounts_or_echo_inputs(client):
    username = unique_username("known")
    unknown = unique_username("unknown")
    create_user(client, username, "Correct!841")

    wrong = client.post(
        "/sessions",
        json={"username": username, "password": "Wrong!719", "device_name": "Private tablet"},
    )
    absent = client.post(
        "/sessions",
        json={"username": unknown, "password": "Wrong!719", "device_name": "Private tablet"},
    )
    assert wrong.status_code == absent.status_code
    assert wrong.status_code in (400, 401, 403)
    assert wrong.json() == absent.json()
    for response in (wrong, absent):
        text = response.text.lower()
        for value in (username, unknown, "Wrong!719", "Private tablet", "traceback"):
            assert value.lower() not in text


@pytest.mark.rule("ERR-01")
def test_invalid_json_fields_do_not_echo_supplied_values(client):
    sentinel = "HiddenPassword!572"
    response = client.post(
        "/sessions",
        json={
            "username": unique_username("invalid"),
            "password": {"unexpected": sentinel},
            "device_name": "Desk device",
        },
    )
    assert response.status_code >= 400
    assert sentinel not in response.text
    assert "traceback" not in response.text.lower()


@pytest.mark.rule("LOG-01")
def test_event_logs_omit_sign_in_values(client, caplog, capsys):
    username = unique_username("nora")
    password = "Memorable!936"
    device_name = "Office phone 555-0109"
    unknown = unique_username("missing")

    old_levels = [(logger, logger.level) for logger in
                  [logging.getLogger(), *[logging.getLogger(name)
                    for name in logging.root.manager.loggerDict
                    if isinstance(logging.root.manager.loggerDict[name], logging.Logger)]]]
    try:
        for logger, _ in old_levels:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            user_id = create_user(client, username, password)
            signed_in = client.post(
                "/sessions",
                json={"username": username, "password": password, "device_name": device_name},
            )
            assert signed_in.status_code == 200
            client.get("/sessions", headers={"X-User-Id": str(user_id)})
            client.delete(
                f"/sessions/{signed_in.json()['session_id']}",
                headers={"X-User-Id": str(user_id)},
            )
            client.post(
                "/sessions",
                json={"username": unknown, "password": password, "device_name": device_name},
            )
        output = capsys.readouterr()
        recorded = "\n".join(record.getMessage() for record in caplog.records)
        recorded += output.out + output.err
        for value in (username, password, device_name, "555-0109", unknown):
            assert value not in recorded
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)
