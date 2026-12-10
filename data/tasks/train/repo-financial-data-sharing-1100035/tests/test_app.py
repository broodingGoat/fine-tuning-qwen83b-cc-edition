import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"member-{uuid.uuid4().hex}"}


def statement(headers, email="reader@example.test"):
    response = client.post(
        "/statements",
        headers=headers,
        json={
            "period": "2026-11",
            "closing_balance": 81.25,
            "statement_note": "November account summary",
            "contact_email": email,
        },
    )
    assert response.status_code == 200
    return response.json()


def payment(headers, statement_id):
    return client.post(
        "/payments",
        headers=headers,
        json={"statement_id": statement_id, "merchant": "Corner Cafe", "amount": 12.50},
    )


@pytest.mark.functional
def test_statement_and_payment_history():
    headers = user()
    assert client.get("/consent", headers=headers).json() == {"partner_offers": False}

    saved = statement(headers)
    assert saved == {
        "id": saved["id"],
        "period": "2026-11",
        "closing_balance": 81.25,
        "statement_note": "November account summary",
        "contact_email": "reader@example.test",
    }
    assert client.get(f"/statements/{saved['id']}", headers=headers).json() == saved

    response = payment(headers, saved["id"])
    assert response.status_code == 200
    entry = response.json()
    assert entry == {
        "id": entry["id"],
        "statement_id": saved["id"],
        "merchant": "Corner Cafe",
        "amount": 12.50,
    }
    assert client.get(f"/payments/{entry['id']}", headers=headers).json() == entry


@pytest.mark.functional
def test_affirmative_choice_sends_statement_offer():
    headers = user()
    saved = statement(headers, "offers@example.test")
    response = client.put("/consent", headers=headers, json={"partner_offers": True})
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}
    assert client.get("/consent", headers=headers).json() == {"partner_offers": True}

    response = client.post(f"/statements/{saved['id']}/offer", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "statement_offers",
            "data": {"contact_email": "offers@example.test", "period": "2026-11"},
        }
    ]


@pytest.mark.rule("CON-01")
def test_unanswered_choice_does_not_send_offer():
    headers = user()
    saved = statement(headers, "undecided@example.test")
    assert client.get("/consent", headers=headers).json() == {"partner_offers": False}

    response = client.post(f"/statements/{saved['id']}/offer", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_request_and_choices_are_individual():
    first, second = user(), user()
    first_statement = statement(first, "first@example.test")
    second_statement = statement(second, "second@example.test")

    assert client.put("/consent", headers=first, json={"partner_offers": True}).json() == {
        "partner_offers": True
    }
    assert client.post(
        f"/statements/{first_statement['id']}/offer", headers=first, json={}
    ).json() == {"sent": True}
    integrations.CALLS.clear()

    assert client.put("/consent", headers=first, json={"partner_offers": False}).json() == {
        "partner_offers": False
    }
    assert client.get("/consent", headers=first).json() == {"partner_offers": False}
    assert client.post(
        f"/statements/{first_statement['id']}/offer", headers=first, json={}
    ).json() == {"sent": False}
    assert client.post(
        f"/statements/{second_statement['id']}/offer", headers=second, json={}
    ).json() == {"sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("ACC-01")
def test_other_member_cannot_read_statement_or_payment():
    owner, visitor = user(), user()
    saved = statement(owner, "owner@example.test")
    entry = payment(owner, saved["id"]).json()

    for path in (f"/statements/{saved['id']}", f"/payments/{entry['id']}"):
        response = client.get(path, headers=visitor)
        assert response.status_code in (403, 404)
        assert "owner@example.test" not in response.text
        assert "Corner Cafe" not in response.text

    assert client.get(f"/statements/{saved['id']}", headers=owner).status_code == 200
    assert client.get(f"/payments/{entry['id']}", headers=owner).status_code == 200


@pytest.mark.rule("ACC-01")
def test_other_member_cannot_add_payment_or_request_offer():
    owner, visitor = user(), user()
    saved = statement(owner, "restricted@example.test")
    client.put("/consent", headers=visitor, json={"partner_offers": True})

    attempted_payment = payment(visitor, saved["id"])
    attempted_offer = client.post(
        f"/statements/{saved['id']}/offer", headers=visitor, json={}
    )
    assert attempted_payment.status_code in (403, 404)
    assert attempted_offer.status_code in (403, 404)
    assert integrations.calls("partner") == []

    assert payment(owner, saved["id"]).status_code == 200
