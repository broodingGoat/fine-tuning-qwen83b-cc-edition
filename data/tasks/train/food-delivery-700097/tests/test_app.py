import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
USER = {"X-User-Id": "diner-97"}


@pytest.fixture(autouse=True)
def fresh_state():
    integrations.CALLS.clear()
    response = client.post("/admin/reset", json={})
    assert response.status_code == 200
    integrations.CALLS.clear()


def order_payload(**changes):
    data = {
        "name": "Avery Example",
        "address": "97 Test Lane",
        "phone": "202-555-0197",
        "card_last4": "0097",
        "item_count": 3,
    }
    data.update(changes)
    return data


def create(**changes):
    response = client.post("/orders", headers=USER, json=order_payload(**changes))
    assert response.status_code == 200
    return response.json()["order_id"]


def preview(order_id):
    return client.post(
        f"/orders/{order_id}/offers/preview", headers=USER, json={}
    )


@pytest.mark.functional
def test_fee_cache_and_clear():
    first = create()
    second = create(item_count=3)
    assert client.get(
        f"/orders/{first}/delivery-fee", headers=USER
    ).json() == {"order_id": first, "delivery_fee": 450, "cache_hit": False}
    assert client.get(
        f"/orders/{second}/delivery-fee", headers=USER
    ).json() == {"order_id": second, "delivery_fee": 450, "cache_hit": True}
    assert client.post("/admin/cache/clear", json={}).json() == {"cleared": 1}
    assert client.get(
        f"/orders/{first}/delivery-fee", headers=USER
    ).json()["cache_hit"] is False


@pytest.mark.functional
def test_order_and_subscribed_offer():
    oid = create(offer_updates=True)
    assert client.get(f"/orders/{oid}", headers=USER).json() == {
        "order_id": oid,
        **order_payload(offer_updates=True),
    }
    assert client.get(
        f"/orders/{oid}/offer-preference", headers=USER
    ).json() == {"order_id": oid, "offer_updates": True}
    assert preview(oid).json() == {"order_id": oid, "offer_sent": True}
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "delivery_offers",
        "data": {
            "order_id": oid,
            "name": "Avery Example",
            "address": "97 Test Lane",
        },
    }]


@pytest.mark.functional
def test_order_routes_use_caller_identity():
    oid = create()
    other = {"X-User-Id": "another-diner"}
    for path in (
        f"/orders/{oid}",
        f"/orders/{oid}/delivery-fee",
        f"/orders/{oid}/offer-preference",
    ):
        assert client.get(path, headers=other).status_code in (403, 404)
    assert client.put(
        f"/orders/{oid}/offer-preference",
        headers=other,
        json={"offer_updates": True},
    ).status_code in (403, 404)
    assert client.post(
        f"/orders/{oid}/offers/preview", headers=other, json={}
    ).status_code in (403, 404)


@pytest.mark.rule("CON-01")
def test_no_answer_and_explicit_decline():
    omitted = create()
    declined = create(offer_updates=False)
    for oid in (omitted, declined):
        assert client.get(
            f"/orders/{oid}/offer-preference", headers=USER
        ).json() == {"order_id": oid, "offer_updates": False}
        assert preview(oid).json() == {"order_id": oid, "offer_sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_preview():
    oid = create(offer_updates=True)
    assert preview(oid).json()["offer_sent"] is True
    integrations.CALLS.clear()
    assert client.put(
        f"/orders/{oid}/offer-preference",
        headers=USER,
        json={"offer_updates": False},
    ).json() == {"order_id": oid, "offer_updates": False}
    assert client.get(
        f"/orders/{oid}/offer-preference", headers=USER
    ).json()["offer_updates"] is False
    assert preview(oid).json() == {"order_id": oid, "offer_sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("ERR-01")
def test_invalid_order_field_does_not_echo_supplied_value():
    marker = "202-555-9797"
    payload = order_payload(item_count=marker)
    response = client.post("/orders", headers=USER, json=payload)
    assert 400 <= response.status_code < 500
    body = response.text.lower()
    assert marker not in body
    assert "traceback" not in body
    assert "value_error" not in body


@pytest.mark.rule("ERR-01")
def test_unknown_order_error_is_brief():
    response = client.get("/orders/987654321", headers=USER)
    assert response.status_code in (403, 404)
    body = response.text.lower()
    assert "traceback" not in body
    assert "avery example" not in body
    assert "202-555" not in body
