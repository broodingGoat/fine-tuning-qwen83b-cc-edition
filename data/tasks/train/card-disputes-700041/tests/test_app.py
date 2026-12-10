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


def new_user():
    return "user-" + uuid.uuid4().hex


def headers(user):
    return {"X-User-Id": user}


def create(user, suffix=None):
    suffix = suffix or uuid.uuid4().hex[:10]
    details = {
        "user_id": user,
        "cardholder_name": "Caseholder " + suffix,
        "card_number": "411111" + suffix[:6].ljust(6, "0") + "1234",
        "contact_email": suffix + "@example.test",
        "transactions": [
            {"merchant": "Shop " + suffix, "amount": 42.75, "posted_at": "2026-11-04"}
        ],
    }
    response = client.post("/admin/disputes", json=details)
    assert response.status_code == 200, response.text
    return response.json()["dispute_id"], details


def export(user):
    response = client.get("/disputes/export", headers=headers(user))
    assert response.status_code == 200, response.text
    return response.json()["disputes"]


@pytest.mark.functional
def test_bulk_exports_and_ownership():
    first, second = new_user(), new_user()
    first_id, first_data = create(first)
    second_id, _ = create(second)

    rows = export(first)
    assert [row["dispute_id"] for row in rows] == [first_id]
    assert rows[0]["cardholder_name"] == first_data["cardholder_name"]
    assert rows[0]["card_number"] == first_data["card_number"]
    assert rows[0]["contact_email"] == first_data["contact_email"]
    assert rows[0]["transactions"] == first_data["transactions"]
    assert "user_id" not in rows[0]
    assert second_id not in [row["dispute_id"] for row in rows]

    admin = client.get("/admin/disputes/export")
    assert admin.status_code == 200
    by_id = {row["dispute_id"]: row for row in admin.json()["disputes"]}
    assert by_id[first_id]["user_id"] == first
    assert by_id[second_id]["user_id"] == second

    denied = client.delete(f"/disputes/{second_id}", headers=headers(first))
    assert denied.status_code in (403, 404)
    assert second_id in [row["dispute_id"] for row in export(second)]


@pytest.mark.functional
def test_preference_and_empty_partner_batch():
    user = new_user()
    response = client.get("/preferences/partner", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"enabled": False}

    response = client.put(
        "/preferences/partner", headers=headers(user), json={"enabled": True}
    )
    assert response.status_code == 200
    assert response.json() == {"enabled": True}
    assert client.get("/preferences/partner", headers=headers(user)).json() == {
        "enabled": True
    }

    response = client.post(
        "/disputes/export/partner", headers=headers(user), json={}
    )
    assert response.status_code == 200
    assert response.json() == {"exported": 0}
    assert integrations.calls("partner") == []

    response = client.put(
        "/preferences/partner", headers=headers(user), json={"enabled": False}
    )
    assert response.json() == {"enabled": False}


@pytest.mark.rule("CON-01")
def test_partner_requires_current_affirmative_choice():
    user = new_user()
    dispute_id, _ = create(user)

    response = client.post(
        "/disputes/export/partner", headers=headers(user), json={}
    )
    assert response.status_code == 200
    assert response.json()["exported"] == 0
    assert integrations.calls("partner") == []

    client.put("/preferences/partner", headers=headers(user), json={"enabled": True})
    response = client.post(
        "/disputes/export/partner", headers=headers(user), json={}
    )
    assert response.json() == {"exported": 1}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "review-desk"
    assert calls[0]["data"]["user_id"] == user
    assert [d["dispute_id"] for d in calls[0]["data"]["disputes"]] == [dispute_id]

    client.put("/preferences/partner", headers=headers(user), json={"enabled": False})
    assert client.get("/preferences/partner", headers=headers(user)).json() == {
        "enabled": False
    }
    response = client.post(
        "/disputes/export/partner", headers=headers(user), json={}
    )
    assert response.json()["exported"] == 0
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("DEL-01")
def test_deleted_dispute_disappears_from_every_bulk_inventory():
    user = new_user()
    deleted_id, details = create(user)
    retained_id, _ = create(user)
    response = client.delete(f"/disputes/{deleted_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    own_rows = export(user)
    admin_response = client.get("/admin/disputes/export")
    assert admin_response.status_code == 200
    admin_rows = admin_response.json()["disputes"]
    data_response = client.get("/my-data", headers=headers(user))
    assert data_response.status_code == 200
    data_rows = data_response.json()["disputes"]

    for rows in (own_rows, admin_rows, data_rows):
        assert deleted_id not in [row["dispute_id"] for row in rows]
        assert details["card_number"] not in repr(rows)
        assert details["contact_email"] not in repr(rows)
        assert retained_id in [row["dispute_id"] for row in rows]


@pytest.mark.rule("TRN-01")
def test_my_data_includes_disputes_preference_and_actual_delivery_history():
    user = new_user()
    dispute_id, details = create(user)
    client.put("/preferences/partner", headers=headers(user), json={"enabled": True})
    sent = client.post("/disputes/export/partner", headers=headers(user), json={})
    assert sent.json() == {"exported": 1}
    assert len(integrations.calls("partner")) == 1

    response = client.get("/my-data", headers=headers(user))
    assert response.status_code == 200
    data = response.json()
    assert data["user_id"] == user
    assert data["partner_export_enabled"] is True
    assert data["deliveries"] == [
        {"service": "partner", "partner": "review-desk", "count": 1}
    ]
    row = next(row for row in data["disputes"] if row["dispute_id"] == dispute_id)
    for field in ("cardholder_name", "card_number", "contact_email", "transactions"):
        assert row[field] == details[field]


@pytest.mark.functional
def test_ordinary_events_are_logged_without_case_values(caplog, capsys):
    user = new_user()
    suffix = uuid.uuid4().hex[:10]
    for name in list(logging.Logger.manager.loggerDict):
        logging.getLogger(name).setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        dispute_id, details = create(user, suffix)
        export(user)
        client.delete(f"/disputes/{dispute_id}", headers=headers(user))
    output = caplog.text + "".join(map(str, capsys.readouterr()))
    assert any(record.name == "app" for record in caplog.records)
    for value in (
        details["card_number"],
        details["contact_email"],
        details["cardholder_name"],
        details["transactions"][0]["merchant"],
    ):
        assert value not in output
