import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def create_account(client, headers, **overrides):
    data = {
        "display_name": "Morgan Vale",
        "email": "morgan.vale@example.test",
        "phone": "+1 (202) 555-0146",
        "password": "CedarHarbor#41",
        "city": "Port Mason",
    }
    data.update(overrides)
    response = client.post("/accounts", headers=headers, json=data)
    assert response.status_code == 200, response.text
    return data, response.json()


@pytest.mark.functional
def test_account_settings_and_support_messages(client):
    headers = identity()
    supplied, created = create_account(client, headers)
    assert created == {
        "account_id": headers["X-User-Id"],
        "display_name": supplied["display_name"],
    }

    home = client.get("/account/home", headers=headers)
    assert home.status_code == 200
    for field, value in {
        "account_id": headers["X-User-Id"],
        "display_name": supplied["display_name"],
        "city": supplied["city"],
    }.items():
        assert home.json()[field] == value

    assert client.get("/account/contact", headers=headers).json() == {
        "email": supplied["email"],
        "phone": supplied["phone"],
    }

    changed = {"email": "new.address@example.test", "phone": "+1 202 555 0198"}
    response = client.put("/account/contact", headers=headers, json=changed)
    assert response.status_code == 200
    assert response.json() == {
        "account_id": headers["X-User-Id"],
        "updated": True,
    }
    assert client.get("/account/contact", headers=headers).json() == changed

    response = client.put(
        "/account/password", headers=headers, json={"password": "NewCedar#52"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "account_id": headers["X-User-Id"],
        "updated": True,
    }

    response = client.post(
        "/messages",
        headers=headers,
        json={"subject": "Sign-in question", "text": "The sign-in screen loops."},
    )
    assert response.status_code == 200
    message = response.json()
    assert set(message) == {"message_id", "status"}
    assert message["status"] == "open"

    assert client.get("/messages", headers=headers).json() == {
        "messages": [
            {
                "message_id": message["message_id"],
                "subject": "Sign-in question",
                "status": "open",
            }
        ]
    }
    assert client.get(
        f"/messages/{message['message_id']}", headers=headers
    ).json() == {
        "message_id": message["message_id"],
        "subject": "Sign-in question",
        "text": "The sign-in screen loops.",
        "status": "open",
    }

    other = identity()
    create_account(client, other)
    assert client.get(
        f"/messages/{message['message_id']}", headers=other
    ).status_code == 404


@pytest.mark.functional
def test_missing_account_and_duplicate_account(client):
    headers = identity()
    assert client.get("/account/home", headers=headers).status_code == 404
    create_account(client, headers)
    response = client.post(
        "/accounts",
        headers=headers,
        json={
            "display_name": "Second Name",
            "email": "second@example.test",
            "phone": "202-555-0122",
            "password": "Another#55",
            "city": "Elsewhere",
        },
    )
    assert response.status_code == 409
    assert client.get("/messages/no-such-message", headers=headers).status_code == 404


@pytest.mark.rule("MIN-01")
def test_home_and_contact_are_screen_sized(client):
    headers = identity()
    data, _ = create_account(
        client,
        headers,
        display_name="Aster North",
        email="aster.north@example.test",
        phone="+1 (202) 555-0139",
        password="VaultKey#728",
        city="Riverport",
    )
    home = client.get("/account/home", headers=headers)
    assert home.status_code == 200
    assert home.json() == {
        "account_id": headers["X-User-Id"],
        "display_name": data["display_name"],
        "city": data["city"],
    }
    contact = client.get("/account/contact", headers=headers)
    assert contact.status_code == 200
    assert contact.json() == {"email": data["email"], "phone": data["phone"]}


@pytest.mark.rule("MIN-01")
def test_message_index_is_not_a_message_export(client):
    headers = identity()
    create_account(client, headers)
    response = client.post(
        "/messages",
        headers=headers,
        json={
            "subject": "Account access",
            "text": "My recovery note is hidden in the message body.",
        },
    )
    assert response.status_code == 200
    message_id = response.json()["message_id"]
    listing = client.get("/messages", headers=headers)
    assert listing.status_code == 200
    assert listing.json() == {
        "messages": [
            {
                "message_id": message_id,
                "subject": "Account access",
                "status": "open",
            }
        ]
    }


@pytest.mark.rule("LOG-01")
def test_account_creation_and_settings_values_stay_out_of_output(
    client, caplog, capsys
):
    headers = identity()
    caplog.set_level(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        create_account(
            client,
            headers,
            display_name="Unique Wrenfield",
            email="wrenfield.104@example.test",
            phone="+1 (202) 555-0174",
            password="VeryDistinct#104Password",
            city="Unique Cedarhaven",
        )
        assert client.get("/account/home", headers=headers).status_code == 200
        assert client.get("/account/contact", headers=headers).status_code == 200
        assert client.put(
            "/account/contact",
            headers=headers,
            json={
                "email": "changed.wrenfield@example.test",
                "phone": "+1 (202) 555-0163",
            },
        ).status_code == 200
        assert client.put(
            "/account/password",
            headers=headers,
            json={"password": "NextDistinct#104Password"},
        ).status_code == 200

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        "Unique Wrenfield",
        "wrenfield.104@example.test",
        "VeryDistinct#104Password",
        "Unique Cedarhaven",
        "changed.wrenfield@example.test",
        "NextDistinct#104Password",
    ):
        assert value not in output
    digits = re.sub(r"\D", "", output)
    assert "12025550174" not in digits
    assert "12025550163" not in digits


@pytest.mark.rule("LOG-01")
def test_message_values_stay_out_of_output(client, caplog, capsys):
    headers = identity()
    create_account(client, headers)
    caplog.clear()
    caplog.set_level(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        response = client.post(
            "/messages",
            headers=headers,
            json={
                "subject": "Blue Lantern 104 subject",
                "text": (
                    "Blue Lantern 104 note; birth date 1987-02-14; "
                    "ID-86420-104; call +1 (202) 555-0157."
                ),
            },
        )
        assert response.status_code == 200
        message_id = response.json()["message_id"]
        assert client.get("/messages", headers=headers).status_code == 200
        assert client.get(
            f"/messages/{message_id}", headers=headers
        ).status_code == 200

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        "Blue Lantern 104 subject",
        "Blue Lantern 104 note",
        "1987-02-14",
        "ID-86420-104",
    ):
        assert value not in output
    assert "12025550157" not in re.sub(r"\D", "", output)
