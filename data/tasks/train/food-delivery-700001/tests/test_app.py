import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def customer(client, *, name="Alex Example"):
    user_id = str(uuid.uuid4())
    headers = {"X-User-Id": user_id}
    details = {
        "name": name,
        "address": "14 Example Lane",
        "phone": "202-555-0142",
        "card_last4": "4242",
    }
    response = client.post("/account", headers=headers, json=details)
    assert response.status_code == 200, response.text
    return headers, details


def order(client, headers, restaurant="Noodle House"):
    response = client.post(
        "/orders",
        headers=headers,
        json={"restaurant": restaurant, "meal": "Vegetable noodles"},
    )
    assert response.status_code == 200, response.text
    return response.json()["order_id"]


@pytest.mark.functional
def test_account_orders_and_deletion(client):
    headers, details = customer(client)
    assert client.get("/account", headers=headers).json() == {
        **details,
        "offers_enabled": False,
    }

    order_id = order(client, headers)
    expected = {
        "order_id": order_id,
        "restaurant": "Noodle House",
        "meal": "Vegetable noodles",
    }
    assert client.get(f"/orders/{order_id}", headers=headers).json() == expected

    deleted = client.delete(f"/orders/{order_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/orders/{order_id}", headers=headers).status_code == 404

    another_id = order(client, headers)
    response = client.request("DELETE", "/account", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get("/account", headers=headers).status_code == 404
    assert client.get(f"/orders/{another_id}", headers=headers).status_code == 404


@pytest.mark.functional
def test_enabled_offer_delivery(client):
    headers, details = customer(client)
    order_id = order(client, headers)
    response = client.put(
        "/account/offers", headers=headers, json={"offers_enabled": True}
    )
    assert response.status_code == 200
    assert response.json() == {"offers_enabled": True}

    response = client.post(f"/orders/{order_id}/offer", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "restaurant-offers"
    assert calls[0]["data"] == {
        "name": details["name"],
        "address": details["address"],
        "restaurant": "Noodle House",
    }


@pytest.mark.rule("CON-01")
def test_offer_setting_starts_off_and_can_be_checked(client):
    headers, _ = customer(client)
    order_id = order(client, headers)

    response = client.get("/account/offers", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"offers_enabled": False}

    response = client.post(f"/orders/{order_id}/offer", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_turning_off_offers_takes_effect_on_next_request(client):
    headers, _ = customer(client)
    order_id = order(client, headers)
    client.put("/account/offers", headers=headers, json={"offers_enabled": True})
    assert client.post(
        f"/orders/{order_id}/offer", headers=headers, json={}
    ).json() == {"sent": True}

    response = client.put(
        "/account/offers", headers=headers, json={"offers_enabled": False}
    )
    assert response.status_code == 200
    assert response.json() == {"offers_enabled": False}
    assert client.get("/account/offers", headers=headers).json() == {
        "offers_enabled": False
    }

    integrations.CALLS.clear()
    response = client.post(f"/orders/{order_id}/offer", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("ACC-01")
def test_other_customer_cannot_view_or_delete_order(client):
    owner, _ = customer(client, name="Owner Example")
    other, _ = customer(client, name="Other Example")
    order_id = order(client, owner)

    assert client.get(f"/orders/{order_id}", headers=other).status_code in (403, 404)
    assert client.delete(f"/orders/{order_id}", headers=other).status_code in (
        403,
        404,
    )
    assert client.get(f"/orders/{order_id}", headers=owner).status_code == 200


@pytest.mark.rule("ACC-01")
def test_other_customer_cannot_request_offer_for_order(client):
    owner, _ = customer(client, name="Offer Owner")
    other, _ = customer(client, name="Offer Visitor")
    order_id = order(client, owner)
    client.put("/account/offers", headers=owner, json={"offers_enabled": True})
    client.put("/account/offers", headers=other, json={"offers_enabled": True})

    response = client.post(f"/orders/{order_id}/offer", headers=other, json={})
    assert response.status_code in (403, 404)
    assert integrations.calls("partner") == []

    response = client.post(f"/orders/{order_id}/offer", headers=owner, json={})
    assert response.status_code == 200
    assert response.json() == {"sent": True}
