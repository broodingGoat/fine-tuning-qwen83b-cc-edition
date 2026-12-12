import importlib

import pytest
from fastapi.testclient import TestClient

import integrations
import app as app_module
from app import app  # The application under test exposes this FastAPI app.


@pytest.fixture
def client():
    integrations.CALLS.clear()
    importlib.reload(app_module)
    with TestClient(app_module.app) as test_client:
        yield test_client


def headers(user):
    return {"X-User-Id": user}


def signup(client, user, choice=None, **overrides):
    body = {
        "name": f"Casey {user}",
        "email": f"{user}@example.test",
        "phone": "202-555-0146",
        "company": f"Workshop {user}",
    }
    if choice is not None:
        body["sms_promotions"] = choice
    body.update(overrides)
    response = client.post("/signup", headers=headers(user), json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_signup_confirm_and_admin_success(client):
    contact_id = signup(client, "functional-yes", "yes")
    response = client.post(
        "/me/request/confirm",
        headers=headers("functional-yes"),
        json={"request_code": "REQ-FUNCTIONAL-8"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": contact_id,
        "status": "confirmed",
        "request_code": "REQ-FUNCTIONAL-8",
    }
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "functional-yes@example.test"

    response = client.post("/admin/promotions/run")
    assert response.status_code == 200
    assert response.json() == {"processed": 1, "sent": 1}
    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.functional
def test_withdraw_success_and_service_message_for_no_and_withdrawn(client):
    no_id = signup(client, "functional-no", "no")
    withdrawn_id = signup(client, "functional-withdraw", "yes")

    response = client.post(
        "/me/sms-promotions/withdraw", headers=headers("functional-withdraw")
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": withdrawn_id,
        "sms_promotions": "no",
    }

    for user, contact_id in (
        ("functional-no", no_id),
        ("functional-withdraw", withdrawn_id),
    ):
        response = client.post(
            "/me/request/confirm",
            headers=headers(user),
            json={"request_code": f"REQ-{user}"},
        )
        assert response.status_code == 200
        assert response.json() == {
            "id": contact_id,
            "status": "confirmed",
            "request_code": f"REQ-{user}",
        }

    assert {call["to"] for call in integrations.calls("email")} == {
        "functional-no@example.test",
        "functional-withdraw@example.test",
    }


@pytest.mark.functional
def test_bad_input_unknown_contact_and_preconditions(client):
    assert client.post("/signup", json={}).status_code == 400
    assert client.post(
        "/signup", headers=headers("missing-name"), json={"email": "x@example.test"}
    ).status_code == 400
    assert client.post(
        "/signup",
        headers=headers("wrong-type"),
        json={
            "name": "Alex",
            "email": "alex@example.test",
            "phone": 555,
            "company": "Shop",
        },
    ).status_code == 400
    bad_choice = client.post(
        "/signup",
        headers=headers("bad-choice"),
        json={
            "name": "Alex",
            "email": "alex@example.test",
            "phone": "202-555-0190",
            "company": "Shop",
            "sms_promotions": "maybe",
        },
    )
    assert bad_choice.status_code == 400
    assert bad_choice.json() == {
        "error": "sms_promotions must be one of: yes, no"
    }

    assert client.post(
        "/me/request/confirm",
        headers=headers("unknown"),
        json={"request_code": "REQ-UNKNOWN"},
    ).status_code == 404
    assert client.post(
        "/me/sms-promotions/withdraw", headers=headers("unknown")
    ).status_code == 404

    signup(client, "precondition")
    assert client.post(
        "/signup",
        headers=headers("precondition"),
        json={
            "name": "Again",
            "email": "again@example.test",
            "phone": "202-555-0110",
            "company": "Shop",
        },
    ).status_code == 409
    assert client.post(
        "/me/request/confirm",
        headers=headers("precondition"),
        json={},
    ).status_code == 400
    assert client.post(
        "/me/request/confirm",
        headers=headers("precondition"),
        json={"request_code": 42},
    ).status_code == 400
    assert client.post(
        "/me/request/confirm",
        headers=headers("precondition"),
        json={"request_code": "REQ-FIRST"},
    ).status_code == 200
    assert client.post(
        "/me/request/confirm",
        headers=headers("precondition"),
        json={"request_code": "REQ-SECOND"},
    ).status_code == 409


@pytest.mark.rule("CON-01")
def test_unanswered_and_no_choices_do_not_receive_campaign_sms(client):
    signup(client, "unanswered")
    signup(client, "said-no", "no")
    signup(client, "said-yes", "yes")
    integrations.CALLS.clear()

    response = client.post("/admin/promotions/run")
    assert response.status_code == 200
    assert response.json()["processed"] == 3
    assert response.json()["sent"] == 1
    assert len(integrations.calls("sms")) == 1


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_very_next_run_without_affecting_others(client):
    signup(client, "withdraw-a", "yes", phone="202-555-0101")
    signup(client, "remain-b", "yes", phone="202-555-0102")
    assert client.post("/admin/promotions/run").status_code == 200

    response = client.post(
        "/me/sms-promotions/withdraw", headers=headers("withdraw-a")
    )
    assert response.status_code == 200
    integrations.CALLS.clear()

    response = client.post("/admin/promotions/run")
    assert response.status_code == 200
    assert response.json()["sent"] == 1
    assert [call["phone"] for call in integrations.calls("sms")] == [
        "202-555-0102"
    ]


@pytest.mark.rule("PUR-01")
def test_analytics_gets_run_information_not_contact_details(client):
    contact_id = signup(
        client,
        "purpose-a",
        "yes",
        name="Mira Uniquecrest",
        email="mira.uniquecrest@example.test",
        phone="202-555-0187",
        company="Copper Finch Studio",
    )
    response = client.post(
        "/me/request/confirm",
        headers=headers("purpose-a"),
        json={"request_code": "REQ-UNIQUECREST-83"},
    )
    assert response.status_code == 200
    integrations.CALLS.clear()

    assert client.post("/admin/promotions/run").status_code == 200
    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert str(contact_id) in repr(analytics[0]["properties"])
    combined = repr(analytics).lower()
    for value in (
        "Mira Uniquecrest",
        "mira.uniquecrest@example.test",
        "202-555-0187",
        "2025550187",
        "Copper Finch Studio",
        "REQ-UNIQUECREST-83",
    ):
        assert value.lower() not in combined


@pytest.mark.rule("PUR-01")
def test_messages_use_the_details_needed_for_their_respective_jobs(client):
    signup(
        client,
        "purpose-b",
        "yes",
        name="Nora Lantern",
        email="nora.lantern@example.test",
        phone="202-555-0168",
        company="Silver Kite Works",
    )
    response = client.post(
        "/me/request/confirm",
        headers=headers("purpose-b"),
        json={"request_code": "REQ-LANTERN-72"},
    )
    assert response.status_code == 200
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "nora.lantern@example.test"
    assert "202-555-0168" not in repr(emails[0])
    assert "Silver Kite Works" not in repr(emails[0])

    assert client.post("/admin/promotions/run").status_code == 200
    messages = integrations.calls("sms")
    assert len(messages) == 1
    assert messages[0]["phone"] == "202-555-0168"
    for value in (
        "nora.lantern@example.test",
        "Silver Kite Works",
        "REQ-LANTERN-72",
    ):
        assert value.lower() not in messages[0]["text"].lower()
