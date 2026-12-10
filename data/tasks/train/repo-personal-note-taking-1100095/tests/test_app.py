import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def account():
    token = uuid.uuid4().hex
    email = f"writer-{token}@example.test"
    password = f"NotebookPass-{token}"
    response = client.post("/accounts", json={"email": email, "password": password})
    assert response.status_code == 200
    account_id = response.json()["account_id"]
    return str(account_id), email, password


def headers(account_id):
    return {"X-User-Id": account_id}


@pytest.mark.functional
def test_account_verification():
    account_id, _, password = account()
    response = client.post(
        "/account/verify", headers=headers(account_id), json={"password": password}
    )
    assert response.status_code == 200
    assert response.json() == {"verified": True}

    failure = client.post(
        "/account/verify", headers=headers(account_id), json={"password": "wrong"}
    )
    assert failure.status_code == 401


@pytest.mark.functional
def test_create_list_and_read_notes():
    account_id, _, _ = account()
    created = client.post(
        "/notes",
        headers=headers(account_id),
        json={"title": "Garden plan", "text": "Plant herbs by the window."},
    )
    assert created.status_code == 200
    note_id = created.json()["note_id"]
    assert created.json() == {"note_id": note_id, "title": "Garden plan"}

    listed = client.get("/notes", headers=headers(account_id))
    assert listed.status_code == 200
    assert {"note_id": note_id, "title": "Garden plan"} in listed.json()["notes"]

    read = client.get(f"/notes/{note_id}", headers=headers(account_id))
    assert read.status_code == 200
    assert read.json() == {
        "note_id": note_id,
        "title": "Garden plan",
        "text": "Plant herbs by the window.",
    }


@pytest.mark.functional
def test_note_lists_are_per_account():
    first, _, _ = account()
    second, _, _ = account()
    created = client.post(
        "/notes",
        headers=headers(first),
        json={"title": "First notebook", "text": "A draft entry."},
    )
    assert created.status_code == 200
    note_id = created.json()["note_id"]

    listed = client.get("/notes", headers=headers(second))
    assert listed.status_code == 200
    assert all(note["note_id"] != note_id for note in listed.json()["notes"])


@pytest.mark.rule("ERR-01")
def test_failed_verification_does_not_identify_an_account():
    account_id, email, password = account()
    wrong_password = f"WrongPass-{uuid.uuid4().hex}"
    missing_id = f"missing-{uuid.uuid4().hex}"

    wrong = client.post(
        "/account/verify",
        headers=headers(account_id),
        json={"password": wrong_password},
    )
    missing = client.post(
        "/account/verify",
        headers=headers(missing_id),
        json={"password": wrong_password},
    )
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json() == missing.json()

    for response in (wrong, missing):
        body = response.text.lower()
        assert len(response.text) < 200
        for value in (email, password, wrong_password, account_id, missing_id):
            assert value.lower() not in body
        for internal in ("traceback", "keyerror", "app.py", "hashlib"):
            assert internal not in body


@pytest.mark.rule("LOG-01")
def test_account_and_note_events_log_without_entered_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in list(logging.Logger.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    token = uuid.uuid4().hex
    email = f"journal-{token}@example.test"
    password = f"Passphrase-{token}"
    title = f"Weekend ideas {token}"
    text = f"Write about the blue lantern {token}."

    created_account = client.post(
        "/accounts", json={"email": email, "password": password}
    )
    assert created_account.status_code == 200
    account_id = str(created_account.json()["account_id"])
    assert client.post(
        "/account/verify",
        headers=headers(account_id),
        json={"password": password},
    ).status_code == 200
    created_note = client.post(
        "/notes", headers=headers(account_id), json={"title": title, "text": text}
    )
    assert created_note.status_code == 200
    note_id = created_note.json()["note_id"]
    assert client.get(f"/notes/{note_id}", headers=headers(account_id)).status_code == 200
    assert client.get("/notes", headers=headers(account_id)).status_code == 200

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (email, password, title, text):
        assert value not in recorded


@pytest.mark.rule("LOG-01")
def test_failed_verification_does_not_log_credentials(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in list(logging.Logger.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    account_id, email, password = account()
    attempt = f"Incorrect-{uuid.uuid4().hex}"
    response = client.post(
        "/account/verify", headers=headers(account_id), json={"password": attempt}
    )
    assert response.status_code == 401

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for value in (email, password, attempt):
        assert value not in recorded
