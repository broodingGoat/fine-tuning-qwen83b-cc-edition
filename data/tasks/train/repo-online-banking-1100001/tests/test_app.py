import importlib

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    import app as app_module

    return TestClient(importlib.reload(app_module).app)


def headers(user):
    return {"X-User-Id": user}


def contact(client, user, email, phone, city):
    response = client.put(
        "/contact",
        headers=headers(user),
        json={
            "marketing_email": email,
            "security_alert_phone": phone,
            "mailing_city": city,
        },
    )
    assert response.status_code == 200
    return response.json()


def preference(client, user, enabled):
    response = client.put(
        "/preferences", headers=headers(user), json={"email_offers": enabled}
    )
    assert response.status_code == 200
    return response.json()


def campaign(client, name="winter-offers"):
    response = client.post(
        "/admin/offers",
        json={
            "campaign": name,
            "subject": "Banking offers",
            "body": "See this month's offers.",
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_contact_details_are_created_updated_and_read(client):
    first = contact(
        client, "customer-a", "first@example.test", "+1 202 555 0101", "Cedar City"
    )
    assert first == {
        "marketing_email": "first@example.test",
        "security_alert_phone": "+1 202 555 0101",
        "mailing_city": "Cedar City",
    }
    updated = contact(
        client, "customer-a", "new@example.test", "+1 202 555 0102", "Oak City"
    )
    assert updated["marketing_email"] == "new@example.test"
    response = client.get("/contact", headers=headers("customer-a"))
    assert response.status_code == 200
    assert response.json() == updated


@pytest.mark.functional
def test_customer_preferences_can_be_read_and_changed(client):
    response = client.get("/preferences", headers=headers("customer-a"))
    assert response.status_code == 200
    assert response.json() == {"email_offers": False}
    assert preference(client, "customer-a", True) == {"email_offers": True}
    assert client.get(
        "/preferences", headers=headers("customer-a")
    ).json() == {"email_offers": True}
    assert preference(client, "customer-a", False) == {"email_offers": False}


@pytest.mark.functional
def test_enabled_campaign_and_campaign_reporting(client):
    contact(
        client, "customer-a", "offers@example.test", "+1 202 555 0103", "Maple City"
    )
    preference(client, "customer-a", True)

    assert campaign(client) == {"sent": 1}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": "offers@example.test",
            "subject": "Banking offers",
            "body": "See this month's offers.",
        }
    ]
    assert any(
        call["event"] == "offer_dispatch"
        and call["properties"]["campaign"] == "winter-offers"
        and call["properties"]["sent"] == 1
        for call in integrations.calls("analytics")
    )


@pytest.mark.functional
def test_banking_alert_uses_the_security_phone(client):
    contact(
        client, "customer-a", "offers@example.test", "+1 202 555 0104", "Pine City"
    )
    response = client.post(
        "/alerts/test",
        headers=headers("customer-a"),
        json={"message": "Test banking alert"},
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("sms") == [
        {
            "service": "sms",
            "phone": "+1 202 555 0104",
            "text": "Test banking alert",
        }
    ]


@pytest.mark.rule("CON-01")
def test_unset_switch_does_not_start_email_campaigns(client):
    contact(
        client, "customer-a", "unset@example.test", "+1 202 555 0110", "Birch City"
    )
    assert client.get(
        "/preferences", headers=headers("customer-a")
    ).json() == {"email_offers": False}

    assert campaign(client) == {"sent": 0}
    assert integrations.calls("email") == []


@pytest.mark.rule("CON-01")
def test_turning_off_offers_takes_effect_for_the_next_campaign(client):
    contact(
        client, "customer-a", "changed@example.test", "+1 202 555 0111", "Elm City"
    )
    preference(client, "customer-a", True)
    assert campaign(client, "first-campaign") == {"sent": 1}

    integrations.CALLS.clear()
    preference(client, "customer-a", False)
    assert client.get(
        "/preferences", headers=headers("customer-a")
    ).json() == {"email_offers": False}
    assert campaign(client, "second-campaign") == {"sent": 0}
    assert integrations.calls("email") == []


@pytest.mark.rule("CON-01")
def test_campaign_uses_each_customers_current_switch(client):
    contact(client, "yes", "yes@example.test", "+1 202 555 0112", "Ash City")
    contact(client, "no", "no@example.test", "+1 202 555 0113", "Beech City")
    preference(client, "yes", True)
    preference(client, "no", False)

    assert campaign(client) == {"sent": 1}
    assert [call["to"] for call in integrations.calls("email")] == [
        "yes@example.test"
    ]


@pytest.mark.rule("PUR-01")
def test_campaign_reporting_does_not_receive_customer_contact_details(client):
    email = "campaign-canary@example.test"
    phone = "+1 202 555 0188"
    city = "Canary Harbour"
    contact(client, "customer-a", email, phone, city)
    preference(client, "customer-a", True)

    assert campaign(client) == {"sent": 1}
    analytics = integrations.calls("analytics")
    assert analytics
    for call in analytics:
        recorded = integrations.flat(call)
        for value in (email, phone, city):
            assert value not in recorded
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_alert_and_email_use_their_respective_contact_channels(client):
    email = "separate-channel@example.test"
    phone = "+1 202 555 0199"
    city = "Willow Harbour"
    contact(client, "customer-a", email, phone, city)
    preference(client, "customer-a", True)

    assert campaign(client) == {"sent": 1}
    response = client.post(
        "/alerts/test",
        headers=headers("customer-a"),
        json={"message": "Test banking alert"},
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}

    assert integrations.calls("email")
    assert integrations.calls("sms")
    for call in integrations.calls("email"):
        assert phone not in integrations.flat(call)
        assert city not in integrations.flat(call)
    for call in integrations.calls("sms"):
        assert email not in integrations.flat(call)
        assert city not in integrations.flat(call)
    assert integrations.calls("partner") == []
