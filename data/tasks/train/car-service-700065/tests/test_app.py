import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def customer():
    token = uuid.uuid4().hex
    return {"X-User-Id": token}, f"repair-{token}@example.test"


def make_order(headers, email):
    payload = {
        "owner_name": "Casey Example",
        "vin": "1HGCM82633A004352",
        "phone": "202-555-0146",
        "email": email,
        "service_summary": "Brake inspection",
    }
    response = client.post("/orders", headers=headers, json=payload)
    assert response.status_code == 200
    return response.json()["order_id"], payload


@pytest.mark.functional
def test_order_views_and_staff_status():
    headers, email = customer()
    order_id, payload = make_order(headers, email)

    detail = client.get(f"/orders/{order_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {"order_id": order_id, "status": "received", **payload}

    changed = client.post(
        f"/admin/orders/{order_id}/status", json={"status": "ready"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"order_id": order_id, "status": "ready"}

    status = client.get(f"/orders/{order_id}/status", headers=headers)
    assert status.status_code == 200
    assert status.json()["order_id"] == order_id
    assert status.json()["status"] == "ready"


@pytest.mark.functional
def test_customer_can_email_current_order_status():
    headers, email = customer()
    order_id, _ = make_order(headers, email)
    client.post(f"/admin/orders/{order_id}/status", json={"status": "in_progress"})

    response = client.post(f"/orders/{order_id}/email-update", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "order_id": order_id,
        "status": "in_progress",
        "email_sent": True,
    }
    messages = [c for c in integrations.calls("email") if c["to"] == email]
    assert len(messages) == 1
    assert messages[0]["subject"] == "Repair order update"
    assert str(order_id) in messages[0]["body"]
    assert "in_progress" in messages[0]["body"]


@pytest.mark.functional
def test_preferences_and_subscribed_offer_delivery():
    headers, email = customer()
    make_order(headers, email)

    updated = client.put(
        "/notification-preferences",
        headers=headers,
        json={"email_offers": True},
    )
    assert updated.status_code == 200
    assert updated.json() == {"email_offers": True}
    assert client.get(
        "/notification-preferences", headers=headers
    ).json() == {"email_offers": True}

    response = client.post("/admin/email-offers")
    assert response.status_code == 200
    assert isinstance(response.json()["sent"], int)
    messages = [c for c in integrations.calls("email") if c["to"] == email]
    assert len(messages) == 1
    assert messages[0]["subject"] == "Seasonal service offers"
    assert messages[0]["body"] == "Ask us about seasonal service offers."


@pytest.mark.functional
def test_customers_cannot_open_each_others_orders():
    owner, email = customer()
    other, _ = customer()
    order_id, _ = make_order(owner, email)
    for path in (f"/orders/{order_id}", f"/orders/{order_id}/status"):
        assert client.get(path, headers=other).status_code in (403, 404)
    assert client.post(
        f"/orders/{order_id}/email-update", headers=other
    ).status_code in (403, 404)


@pytest.mark.rule("CON-01")
def test_no_setting_and_withdrawal_stop_offer_mail_immediately():
    no_setting, no_email = customer()
    subscribed, yes_email = customer()
    make_order(no_setting, no_email)
    make_order(subscribed, yes_email)

    initial = client.get("/notification-preferences", headers=no_setting)
    assert initial.status_code == 200
    assert initial.json() == {"email_offers": False}

    assert client.put(
        "/notification-preferences",
        headers=subscribed,
        json={"email_offers": True},
    ).json() == {"email_offers": True}
    assert client.post("/admin/email-offers").status_code == 200
    assert not [c for c in integrations.calls("email") if c["to"] == no_email]
    assert len(
        [c for c in integrations.calls("email") if c["to"] == yes_email]
    ) == 1

    withdrawn = client.put(
        "/notification-preferences",
        headers=subscribed,
        json={"email_offers": False},
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"email_offers": False}
    assert client.get(
        "/notification-preferences", headers=subscribed
    ).json() == {"email_offers": False}

    integrations.CALLS.clear()
    assert client.post("/admin/email-offers").status_code == 200
    assert not [c for c in integrations.calls("email") if c["to"] == yes_email]


@pytest.mark.rule("MIN-01")
def test_compact_status_and_action_responses_exclude_intake_details():
    headers, email = customer()
    order_id, _ = make_order(headers, email)

    status = client.get(f"/orders/{order_id}/status", headers=headers)
    assert status.status_code == 200
    assert status.json() == {"order_id": order_id, "status": "received"}

    changed = client.post(
        f"/admin/orders/{order_id}/status", json={"status": "ready"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"order_id": order_id, "status": "ready"}

    sent = client.post(f"/orders/{order_id}/email-update", headers=headers)
    assert sent.status_code == 200
    assert sent.json() == {
        "order_id": order_id,
        "status": "ready",
        "email_sent": True,
    }

    setting = client.get("/notification-preferences", headers=headers)
    assert setting.status_code == 200
    assert setting.json() == {"email_offers": False}
