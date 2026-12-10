import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def accounts():
    def make():
        user_id = "user-" + uuid.uuid4().hex
        password = "Initial-" + uuid.uuid4().hex
        response = client.post(
            "/admin/accounts",
            json={
                "user_id": user_id,
                "password": password,
                "recovery_email": f"{user_id}@example.test",
            },
        )
        assert response.status_code == 200
        assert response.json() == {"created": True}
        return user_id, password

    return make


def headers(user_id):
    return {"X-User-Id": user_id}


def open_session(user_id, password, label="Desk computer"):
    return client.post(
        "/sessions",
        headers=headers(user_id),
        json={"password": password, "device_label": label},
    )


@pytest.mark.functional
def test_session_lifecycle(accounts):
    user_id, password = accounts()
    created = open_session(user_id, password)
    assert created.status_code == 200
    session = created.json()
    assert type(session["session_id"]) is int
    assert session == {
        "session_id": session["session_id"],
        "device_label": "Desk computer",
        "active": True,
    }

    path = f"/sessions/{session['session_id']}"
    assert client.get(path, headers=headers(user_id)).json() == session
    assert client.get("/sessions", headers=headers(user_id)).json() == {
        "sessions": [session]
    }

    updated = client.patch(
        path, headers=headers(user_id), json={"device_label": "Travel laptop"}
    )
    assert updated.status_code == 200
    assert updated.json() == {**session, "device_label": "Travel laptop"}

    revoked = client.delete(path, headers=headers(user_id))
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": True}
    assert client.get("/sessions", headers=headers(user_id)).json() == {
        "sessions": []
    }


@pytest.mark.functional
def test_password_change_closes_sessions(accounts):
    user_id, old_password = accounts()
    first = open_session(user_id, old_password)
    assert first.status_code == 200
    session_id = first.json()["session_id"]

    new_password = "Replacement-" + uuid.uuid4().hex
    changed = client.post(
        "/account/password",
        headers=headers(user_id),
        json={"current_password": old_password, "new_password": new_password},
    )
    assert changed.status_code == 200
    assert changed.json() == {"changed": True}
    assert client.get("/sessions", headers=headers(user_id)).json() == {
        "sessions": []
    }
    assert client.get(
        f"/sessions/{session_id}", headers=headers(user_id)
    ).status_code == 404
    assert open_session(user_id, old_password).status_code == 401
    assert open_session(user_id, new_password).status_code == 200


@pytest.mark.rule("ACC-01")
def test_session_ids_cannot_cross_accounts(accounts):
    owner, owner_password = accounts()
    other, other_password = accounts()
    owned = open_session(owner, owner_password, "Owner's tablet")
    assert owned.status_code == 200
    session_id = owned.json()["session_id"]
    path = f"/sessions/{session_id}"
    missing = f"/sessions/{session_id + 1000000}"

    for method, kwargs in (
        ("get", {}),
        ("patch", {"json": {"device_label": "Renamed elsewhere"}}),
        ("delete", {}),
    ):
        foreign = getattr(client, method)(path, headers=headers(other), **kwargs)
        absent = getattr(client, method)(missing, headers=headers(other), **kwargs)
        assert foreign.status_code == absent.status_code == 404
        assert foreign.json() == absent.json()
        assert "Owner's tablet" not in foreign.text

    assert client.get(path, headers=headers(owner)).json() == owned.json()
    assert client.get("/sessions", headers=headers(other)).json() == {
        "sessions": []
    }
    assert open_session(other, other_password).status_code == 200


@pytest.mark.rule("ERR-01")
def test_login_errors_do_not_identify_accounts(accounts):
    user_id, password = accounts()
    unknown = "absent-" + uuid.uuid4().hex
    attempt = {"password": "Incorrect-" + password, "device_label": "Phone"}

    existing_response = client.post(
        "/sessions", headers=headers(user_id), json=attempt
    )
    unknown_response = client.post(
        "/sessions", headers=headers(unknown), json=attempt
    )
    assert existing_response.status_code == unknown_response.status_code == 401
    assert existing_response.json() == unknown_response.json()
    for response in (existing_response, unknown_response):
        assert password not in response.text
        assert user_id not in response.text
        assert unknown not in response.text
        assert "traceback" not in response.text.lower()


@pytest.mark.rule("ERR-01")
def test_bad_input_does_not_echo_its_value(accounts):
    user_id, _ = accounts()
    canary = "secret-555-0142@example.test"
    response = client.post(
        "/sessions",
        headers=headers(user_id),
        json={"password": {"unexpected": canary}, "device_label": "Phone"},
    )
    assert 400 <= response.status_code < 500
    assert canary not in response.text
    assert "traceback" not in response.text.lower()
    assert "exception" not in response.text.lower()
