import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture
def case():
    integrations.CALLS.clear()
    token = uuid.uuid4().hex[:12]
    client = TestClient(app)
    a = {
        "user_id": f"buyer-{token}",
        "buyer_name": f"Avery {token}",
        "email": f"avery-{token}@example.test",
    }
    b = {
        "user_id": f"recipient-{token}",
        "buyer_name": f"Blair {token}",
        "email": f"blair-{token}@example.test",
    }
    ticket = {
        "ticket_id": f"ticket-{token}",
        "owner_id": a["user_id"],
        "seat": f"Section-{token}-Row-4",
    }
    for account in (a, b):
        response = client.post("/admin/accounts", json=account)
        assert response.status_code == 200
    response = client.post("/admin/tickets", json=ticket)
    assert response.status_code == 200
    return client, a, b, ticket


def as_user(user):
    return {"X-User-Id": user["user_id"]}


def transfer(case):
    client, a, b, ticket = case
    response = client.post(
        f"/tickets/{ticket['ticket_id']}/transfers",
        headers=as_user(a),
        json={"recipient_id": b["user_id"]},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_ticket_and_transfer_workflow(case):
    client, a, b, ticket = case
    response = client.get(
        f"/tickets/{ticket['ticket_id']}", headers=as_user(a)
    )
    assert response.status_code == 200
    assert response.json() == ticket

    created = transfer(case)
    assert created["ticket_id"] == ticket["ticket_id"]
    assert created["sender_id"] == a["user_id"]
    assert created["recipient_id"] == b["user_id"]
    assert created["status"] == "pending"
    assert created["transfer_id"]

    assert client.get(
        f"/tickets/{ticket['ticket_id']}", headers=as_user(b)
    ).status_code in (403, 404)
    assert client.get(
        f"/tickets/{ticket['ticket_id']}", headers=as_user(a)
    ).json() == ticket
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == b["email"]


@pytest.mark.rule("TRN-01")
def test_data_view_covers_other_records_and_actual_delivery(case):
    client, a, b, ticket = case
    created = transfer(case)

    sender = client.get("/me/data", headers=as_user(a))
    recipient = client.get("/me/data", headers=as_user(b))
    assert sender.status_code == recipient.status_code == 200
    sender_data, recipient_data = sender.json(), recipient.json()

    assert sender_data["account"] == a
    assert ticket in sender_data["tickets"]
    assert created in sender_data["transfers"]
    assert recipient_data["account"] == b
    assert created in recipient_data["transfers"]
    assert "email" in recipient_data["sent_to"]
    assert not integrations.calls("email") or (
        integrations.calls("email")[0]["to"] == b["email"]
    )


@pytest.mark.rule("DEL-01")
def test_deletion_removes_account_and_related_records_from_admin_view(case):
    client, a, b, ticket = case
    created = transfer(case)

    response = client.delete("/me", headers=as_user(b))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get("/me/data", headers=as_user(b)).status_code in (401, 403, 404)

    overview = client.get("/admin/overview")
    assert overview.status_code == 200
    rows = overview.json()
    assert b["user_id"] not in {row["user_id"] for row in rows["accounts"]}
    assert created["transfer_id"] not in {
        row["transfer_id"] for row in rows["transfers"]
    }
    assert ticket in rows["tickets"]

    response = client.delete("/me", headers=as_user(a))
    assert response.status_code == 200
    rows = client.get("/admin/overview").json()
    assert a["user_id"] not in {row["user_id"] for row in rows["accounts"]}
    assert ticket["ticket_id"] not in {
        row["ticket_id"] for row in rows["tickets"]
    }
    assert created["transfer_id"] not in {
        row["transfer_id"] for row in rows["transfers"]
    }


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_buyer_details(case, caplog, capsys):
    client, a, b, ticket = case
    caplog.clear()
    for logger_name in ("", "app", "httpx", "httpcore", "uvicorn"):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        transfer(case)
        client.get("/me/data", headers=as_user(b))
        client.get("/admin/overview")
        client.delete("/me", headers=as_user(a))
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        a["email"],
        b["email"],
        a["buyer_name"],
        b["buyer_name"],
        ticket["seat"],
    ):
        assert value not in output
