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


def identity():
    return {"X-User-Id": f"attendee-{uuid.uuid4().hex}"}


def register(headers, **changes):
    payload = {
        "name": "Morgan Vale",
        "company": "North Hall Displays",
        "dietary_needs": "vegetarian",
        "email": f"morgan-{uuid.uuid4().hex}@example.test",
    }
    payload.update(changes)
    response = client.post("/accounts", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return payload, response.json()


def messages_to(email):
    return [
        call for call in integrations.calls("email")
        if call["to"] == email
    ]


@pytest.mark.functional
def test_account_badge_preference_and_deletion():
    headers = identity()
    supplied, created = register(headers)
    assert created.keys() == {
        "account_id", "name", "company", "dietary_needs", "email",
        "offers_enabled",
    }
    assert created["offers_enabled"] is False
    assert client.get("/accounts/me", headers=headers).json() == created
    assert client.get("/badges/me", headers=headers).json() == {
        "account_id": created["account_id"],
        "name": supplied["name"],
        "company": supplied["company"],
    }

    changed = client.patch(
        "/accounts/me/offers", headers=headers, json={"offers_enabled": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "account_id": created["account_id"], "offers_enabled": True
    }
    campaign = client.post("/admin/offers", json={"message": "See the expo"})
    assert campaign.status_code == 200
    assert isinstance(campaign.json()["sent"], int)
    assert messages_to(supplied["email"]) == [{
        "service": "email",
        "to": supplied["email"],
        "subject": "Exhibitor offers",
        "body": "See the expo",
    }]

    assert client.delete("/accounts/me", headers=headers).json() == {
        "deleted": True
    }
    assert client.get("/accounts/me", headers=headers).status_code == 404
    assert client.get("/badges/me", headers=headers).status_code == 404
    client.post("/admin/offers", json={"message": "Another expo"})
    assert len(messages_to(supplied["email"])) == 1


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_enroll_attendee_in_offers():
    headers = identity()
    supplied, created = register(headers)
    assert created["offers_enabled"] is False
    response = client.post("/admin/offers", json={"message": "New exhibitors"})
    assert response.status_code == 200
    assert messages_to(supplied["email"]) == []
    client.delete("/accounts/me", headers=headers)


@pytest.mark.rule("CON-01")
def test_withdrawal_stops_the_next_campaign():
    headers = identity()
    supplied, _ = register(headers)
    assert client.patch(
        "/accounts/me/offers", headers=headers, json={"offers_enabled": True}
    ).json()["offers_enabled"] is True
    client.post("/admin/offers", json={"message": "First"})
    assert len(messages_to(supplied["email"])) == 1

    response = client.patch(
        "/accounts/me/offers", headers=headers, json={"offers_enabled": False}
    )
    assert response.status_code == 200
    assert response.json()["offers_enabled"] is False
    client.post("/admin/offers", json={"message": "Second"})
    assert len(messages_to(supplied["email"])) == 1
    client.delete("/accounts/me", headers=headers)


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_account_have_uninformative_errors():
    headers = identity()
    canary = f"private-{uuid.uuid4().hex}@example.test"
    response = client.post("/accounts", headers=headers, json={
        "name": "Taylor",
        "company": "Hall C",
        "dietary_needs": "none",
        "email": [canary],
    })
    assert 400 <= response.status_code < 500
    assert canary not in response.text
    assert "Traceback" not in response.text
    assert "ValidationError" not in response.text

    absent = f"missing-{uuid.uuid4().hex}"
    response = client.get("/accounts/me", headers={"X-User-Id": absent})
    assert 400 <= response.status_code < 500
    assert absent not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_print_attendee_values(caplog, capsys):
    headers = identity()
    email = f"distinct-{uuid.uuid4().hex}@example.test"
    name = f"Marin-{uuid.uuid4().hex}"
    company = f"Booth-{uuid.uuid4().hex}"
    dietary = f"meal-note-{uuid.uuid4().hex}"

    logging.getLogger("app").setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        _, created = register(
            headers, email=email, name=name, company=company,
            dietary_needs=dietary
        )
        client.get("/badges/me", headers=headers)
        client.patch(
            "/accounts/me/offers", headers=headers,
            json={"offers_enabled": True}
        )
        client.post("/admin/offers", json={"message": "Visit the booths"})
        client.delete("/accounts/me", headers=headers)

    printed = capsys.readouterr()
    output = caplog.text + printed.out + printed.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (email, name, company, dietary):
        assert value not in output
