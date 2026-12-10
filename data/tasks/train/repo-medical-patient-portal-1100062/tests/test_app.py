import logging
import re

import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture(autouse=True)
def empty_portal():
    app.state.accounts.clear()
    app.state.next_account_id = 1
    app.state.next_entry_id = 1


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user_id, email, phone="202-555-0134", dob="1984-07-19"):
    response = client.post(
        "/admin/accounts",
        json={
            "user_id": user_id,
            "email": email,
            "recovery_phone": phone,
            "date_of_birth": dob,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["account_id"]


def headers(user_id):
    return {"X-User-Id": str(user_id)}


@pytest.mark.functional
def test_account_settings_and_access_history(client):
    account_id = create(client, 8101, "mara@example.test")
    root = f"/accounts/{account_id}"
    h = headers(8101)

    account = client.get(root, headers=h)
    assert account.status_code == 200
    assert account.json() == {
        "account_id": account_id,
        "email": "mara@example.test",
        "recovery_phone": "202-555-0134",
        "date_of_birth": "1984-07-19",
    }

    changed = client.patch(
        root + "/email", headers=h, json={"email": "mara.new@example.test"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"account_id": account_id, "email": "mara.new@example.test"}
    assert client.get(root, headers=h).json()["email"] == "mara.new@example.test"

    first = client.post(
        root + "/access",
        headers=h,
        json={"location": "North campus", "signed_in_at": "2026-12-01T09:15:00Z"},
    )
    second = client.post(
        root + "/access",
        headers=h,
        json={"location": "Home", "signed_in_at": "2026-12-02T18:30:00Z"},
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["entry_id"] != second.json()["entry_id"]
    history = client.get(root + "/access", headers=h)
    assert history.status_code == 200
    assert history.json() == {
        "account_id": account_id,
        "access_history": [first.json(), second.json()],
    }
    detail = client.get(
        root + f"/access/{first.json()['entry_id']}", headers=h
    )
    assert detail.status_code == 200
    assert detail.json() == first.json()


@pytest.mark.functional
def test_conflicting_email_and_unknown_access_entry(client):
    one = create(client, 8101, "one@example.test")
    create(client, 8102, "two@example.test")
    response = client.patch(
        f"/accounts/{one}/email",
        headers=headers(8101),
        json={"email": "two@example.test"},
    )
    assert response.status_code == 409
    assert client.get(f"/accounts/{one}", headers=headers(8101)).json()["email"] == "one@example.test"
    assert client.post(
        "/admin/accounts",
        json={
            "user_id": 8103,
            "email": "two@example.test",
            "recovery_phone": "202-555-0140",
            "date_of_birth": "1975-01-03",
        },
    ).status_code == 409
    assert client.get(
        f"/accounts/{one}/access/99999", headers=headers(8101)
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_account_ids_and_entry_ids_cannot_cross_users(client):
    alice = create(client, 8101, "alice@example.test")
    bob = create(
        client, 8102, "bob@example.test", "202-555-0198", "1971-05-23"
    )
    entry = client.post(
        f"/accounts/{bob}/access",
        headers=headers(8102),
        json={"location": "East clinic", "signed_in_at": "2026-11-04T12:00:00Z"},
    ).json()["entry_id"]

    attempts = [
        client.get(f"/accounts/{bob}", headers=headers(8101)),
        client.get(f"/accounts/{bob}/access", headers=headers(8101)),
        client.get(f"/accounts/{bob}/access/{entry}", headers=headers(8101)),
        client.post(
            f"/accounts/{bob}/access",
            headers=headers(8101),
            json={"location": "Unauthorized", "signed_in_at": "2026-12-03"},
        ),
        client.patch(
            f"/accounts/{bob}/email",
            headers=headers(8101),
            json={"email": "stolen@example.test"},
        ),
        client.get(f"/accounts/{alice}/access/{entry}", headers=headers(8101)),
        client.get(f"/accounts/{bob}"),
    ]
    for response in attempts:
        assert response.status_code in (401, 403, 404)
        assert "bob@example.test" not in response.text
        assert "202-555-0198" not in response.text
        assert "East clinic" not in response.text
    assert client.get(f"/accounts/{bob}", headers=headers(8102)).json()["email"] == "bob@example.test"
    assert len(
        client.get(f"/accounts/{bob}/access", headers=headers(8102)).json()["access_history"]
    ) == 1


@pytest.mark.rule("ERR-01")
def test_invalid_requests_and_conflicts_have_short_generic_errors(client):
    create(client, 8101, "existing@example.test")
    bad_path = "path-canary@example.test"
    bad_body = "body-canary@example.test"
    requests = [
        client.get(f"/accounts/{bad_path}", headers=headers(8101)),
        client.post(
            "/admin/accounts",
            json={
                "user_id": bad_body,
                "email": "fresh@example.test",
                "recovery_phone": "202-555-0141",
                "date_of_birth": "1991-03-08",
            },
        ),
        client.post(
            "/admin/accounts",
            json={
                "user_id": 8102,
                "email": "existing@example.test",
                "recovery_phone": "202-555-0166",
                "date_of_birth": "1992-04-09",
            },
        ),
    ]
    for response in requests:
        assert 400 <= response.status_code < 500
        text = response.text.lower()
        assert bad_path not in text
        assert bad_body not in text
        assert "existing@example.test" not in text
        assert "202-555-0166" not in text
        assert "traceback" not in text
        assert "validationerror" not in text
        assert "input_value" not in text
        assert len(response.text) < 120


@pytest.mark.rule("LOG-01")
def test_routine_events_do_not_put_account_values_in_logs(client, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for name in logging.root.manager.loggerDict:
        logging.getLogger(name).setLevel(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        account_id = create(
            client, 8101, "log-canary@example.test", "202-555-0177", "1968-02-14"
        )
        client.get(f"/accounts/{account_id}", headers=headers(8101))
        client.patch(
            f"/accounts/{account_id}/email",
            headers=headers(8101),
            json={"email": "changed-canary@example.test"},
        )
        entry = client.post(
            f"/accounts/{account_id}/access",
            headers=headers(8101),
            json={
                "location": "Orchid corridor canary",
                "signed_in_at": "2026-12-06T14:20:00Z",
            },
        ).json()["entry_id"]
        client.get(f"/accounts/{account_id}/access", headers=headers(8101))
        client.get(
            f"/accounts/{account_id}/access/{entry}", headers=headers(8101)
        )

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        "log-canary@example.test",
        "changed-canary@example.test",
        "1968-02-14",
        "Orchid corridor canary",
        "2026-12-06T14:20:00Z",
    ):
        assert value not in output
    assert "2025550177" not in re.sub(r"\D", "", output)
