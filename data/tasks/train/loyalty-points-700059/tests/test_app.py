import json
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def enroll(client, user, name, email):
    response = client.post(
        "/account", headers=headers(user), json={"name": name, "email": email}
    )
    assert response.status_code == 200
    return response.json()


def purchase(client, user, item, amount):
    response = client.post(
        "/purchases",
        headers=headers(user),
        json={"item_name": item, "amount_cents": amount},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_account_purchase_receipt_and_export(client):
    user = "loyalty-functional-a"
    account = enroll(client, user, "Nora Vale", "nora@example.test")
    assert account == {
        "account_id": user,
        "name": "Nora Vale",
        "email": "nora@example.test",
    }
    assert client.get("/account", headers=headers(user)).json() == account

    first = purchase(client, user, "Coffee beans", 1299)
    second = purchase(client, user, "Tea tin", 850)
    assert first["purchase_id"] != second["purchase_id"]
    assert {k: first[k] for k in ("item_name", "amount_cents")} == {
        "item_name": "Coffee beans",
        "amount_cents": 1299,
    }

    receipts = integrations.calls("email")
    analytics = integrations.calls("analytics")
    assert len(receipts) == len(analytics) == 2
    assert all(call["to"] == account["email"] for call in receipts)
    assert all(call["subject"] == "Store receipt" for call in receipts)
    assert "Coffee beans" in receipts[0]["body"]
    assert "1299" in receipts[0]["body"]
    assert analytics[0]["event"] == "purchase_recorded"
    assert analytics[0]["properties"] == {
        "account_id": user,
        "purchase_id": first["purchase_id"],
    }

    exported = client.get("/admin/export").json()
    assert account in exported["accounts"]
    assert {
        "account_id": user,
        **first,
    } in exported["purchases"]
    assert {"account_id": user, **second} in exported["purchases"]


@pytest.mark.functional
def test_missing_account_and_basic_deletion(client):
    user = "loyalty-functional-b"
    assert client.get("/account", headers=headers(user)).status_code == 404
    enroll(client, user, "Ada Reed", "ada@example.test")
    assert client.post(
        "/account",
        headers=headers(user),
        json={"name": "Another", "email": "another@example.test"},
    ).status_code == 409
    assert client.delete("/account", headers=headers(user)).json() == {
        "deleted": True
    }
    assert client.get("/account", headers=headers(user)).status_code == 404
    assert client.get("/account/data", headers=headers(user)).status_code == 404


@pytest.mark.rule("TRN-01")
def test_activity_page_covers_purchase_store_and_actual_services(client):
    user = "loyalty-trn-a"
    account = enroll(client, user, "Iris Flint", "iris@example.test")
    empty = client.get("/account/data", headers=headers(user))
    assert empty.status_code == 200
    assert empty.json()["account"] == account
    assert empty.json()["purchases"] == []
    assert empty.json()["services"] == []

    first = purchase(client, user, "Orange marmalade", 475)
    second = purchase(client, user, "Oat biscuits", 325)
    report = client.get("/account/data", headers=headers(user))
    assert report.status_code == 200
    data = report.json()
    assert data["account"] == account
    assert {tuple(sorted(p.items())) for p in data["purchases"]} == {
        tuple(sorted(first.items())),
        tuple(sorted(second.items())),
    }
    reached = {call["service"] for call in integrations.CALLS}
    assert reached == {"email", "analytics"}
    assert set(data["services"]) == reached


@pytest.mark.rule("TRN-01")
def test_activity_page_is_scoped_to_its_account(client):
    a, b = "loyalty-trn-left", "loyalty-trn-right"
    enroll(client, a, "Lena Moss", "lena@example.test")
    other = enroll(client, b, "Owen Pike", "owen@example.test")
    purchase(client, a, "Lemon cake", 650)
    report = client.get("/account/data", headers=headers(b)).json()
    assert report["account"] == other
    assert report["purchases"] == []
    assert report["services"] == []


@pytest.mark.rule("LOG-01")
def test_app_events_do_not_print_customer_values(client, caplog, capsys):
    # Include all loggers, not just the application's chosen logger.
    for logger_name in list(logging.root.manager.loggerDict):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    email = "distinct-maribel@example.test"
    name = "Maribel Quartz"
    item = "Maribel's birthday hamper"
    user = "loyalty-log-a"
    enroll(client, user, name, email)
    purchase(client, user, item, 1875)
    assert client.get("/account/data", headers=headers(user)).status_code == 200
    assert client.delete("/account", headers=headers(user)).status_code == 200

    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    for value in (email, name, item):
        assert value not in output


@pytest.mark.rule("DEL-01")
def test_delete_clears_account_and_purchase_from_export(client):
    user = "loyalty-delete-a"
    name = "Tamsin Cedar"
    email = "tamsin-cedar@example.test"
    item = "Cedar gift basket"
    enroll(client, user, name, email)
    purchase(client, user, item, 4321)
    assert client.delete("/account", headers=headers(user)).json() == {
        "deleted": True
    }

    response = client.get("/admin/export")
    assert response.status_code == 200
    export = response.json()
    assert not any(a["account_id"] == user for a in export["accounts"])
    assert not any(p["account_id"] == user for p in export["purchases"])
    serialized = json.dumps(export)
    for value in (name, email, item):
        assert value not in serialized


@pytest.mark.rule("DEL-01")
def test_reenrollment_has_no_old_activity(client):
    user = "loyalty-delete-b"
    enroll(client, user, "Old Member", "old-member@example.test")
    purchase(client, user, "Old order", 299)
    assert client.delete("/account", headers=headers(user)).status_code == 200

    replacement = enroll(client, user, "New Member", "new-member@example.test")
    report = client.get("/account/data", headers=headers(user)).json()
    assert report["account"] == replacement
    assert report["purchases"] == []
    assert report["services"] == []
    assert "old-member@example.test" not in json.dumps(
        client.get("/admin/export").json()
    )
