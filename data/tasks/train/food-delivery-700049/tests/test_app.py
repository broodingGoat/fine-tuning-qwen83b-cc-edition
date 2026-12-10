import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def headers():
    return {"X-User-Id": "customer-" + uuid.uuid4().hex}


def sample(suffix="one"):
    return {
        "external_order_id": "delivery-" + suffix,
        "name": "Aria Example",
        "address": "73 Cypress Lane, Testville",
        "phone": "555-019-7843",
        "card_last4": "8462",
    }


def imported(headers, *orders):
    response = client.post("/orders/import", headers=headers, json={"orders": list(orders)})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_import_and_list_orders(headers):
    first, second = sample("first"), sample("second")
    result = imported(headers, first, second)
    assert result["imported"] == 2
    assert len(result["order_ids"]) == 2
    assert len(set(result["order_ids"])) == 2

    response = client.get("/orders", headers=headers)
    assert response.status_code == 200
    by_id = {order["id"]: order for order in response.json()["orders"]}
    for order_id, source in zip(result["order_ids"], (first, second)):
        assert by_id[order_id] == {"id": order_id, **source}

    other = {"X-User-Id": "customer-" + uuid.uuid4().hex}
    assert client.get("/orders", headers=other).json()["orders"] == []


@pytest.mark.functional
def test_preference_and_offer_handoff(headers):
    order_id = imported(headers, sample())[ "order_ids"][0]
    response = client.put(
        "/preferences/offer-sharing", headers=headers, json={"enabled": True}
    )
    assert response.status_code == 200
    assert response.json() == {"enabled": True}
    assert client.get("/preferences/offer-sharing", headers=headers).json() == {
        "enabled": True
    }

    response = client.post(f"/orders/{order_id}/offer-share", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"order_id": order_id, "shared": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "local-offers",
            "data": {
                "order_id": order_id,
                "name": "Aria Example",
                "address": "73 Cypress Lane, Testville",
            },
        }
    ]


@pytest.mark.rule("CON-01")
def test_offer_sharing_requires_current_yes(headers):
    order_id = imported(headers, sample())[ "order_ids"][0]

    assert client.get("/preferences/offer-sharing", headers=headers).json() == {
        "enabled": False
    }
    response = client.post(f"/orders/{order_id}/offer-share", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"order_id": order_id, "shared": False}
    assert integrations.calls("partner") == []

    assert client.put(
        "/preferences/offer-sharing", headers=headers, json={"enabled": True}
    ).json() == {"enabled": True}
    assert client.post(
        f"/orders/{order_id}/offer-share", headers=headers, json={}
    ).json()["shared"] is True
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/preferences/offer-sharing", headers=headers, json={"enabled": False}
    ).json() == {"enabled": False}
    assert client.get("/preferences/offer-sharing", headers=headers).json() == {
        "enabled": False
    }
    assert client.post(
        f"/orders/{order_id}/offer-share", headers=headers, json={}
    ).json()["shared"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_imported_values(headers, caplog, capsys):
    order = {
        "external_order_id": "delivery-canary-9e4c",
        "name": "Marin Canary",
        "address": "91 Lantern Walk, Testville",
        "phone": "(555) 019-7328",
        "card_last4": "8647",
    }
    loggers = [
        item for item in logging.Logger.manager.loggerDict.values()
        if isinstance(item, logging.Logger)
    ]
    previous = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        caplog.set_level(logging.DEBUG)
        order_id = imported(headers, order)["order_ids"][0]
        client.put(
            "/preferences/offer-sharing", headers=headers, json={"enabled": True}
        )
        client.post(f"/orders/{order_id}/offer-share", headers=headers, json={})
        client.get("/your-data", headers=headers)
        output = capsys.readouterr()
        text = caplog.text + output.out + output.err
    finally:
        for logger, level in previous:
            logger.setLevel(level)

    assert any(record.name == "app" for record in caplog.records)
    for value in (
        order["external_order_id"],
        order["name"],
        order["address"],
        order["card_last4"],
    ):
        assert value not in text
    digits = re.sub(r"\D", "", text)
    assert "5550197328" not in digits


@pytest.mark.rule("TRN-01")
def test_your_data_includes_all_orders_and_past_handoffs(headers):
    first, second = sample("audit-a"), sample("audit-b")
    ids = imported(headers, first, second)["order_ids"]
    client.put("/preferences/offer-sharing", headers=headers, json={"enabled": True})
    assert client.post(
        f"/orders/{ids[0]}/offer-share", headers=headers, json={}
    ).json()["shared"] is True
    client.put("/preferences/offer-sharing", headers=headers, json={"enabled": False})

    response = client.get("/your-data", headers=headers)
    assert response.status_code == 200
    page = response.json()
    assert page["offer_sharing"] is False
    assert {order["id"]: order for order in page["orders"]} == {
        ids[0]: {"id": ids[0], **first},
        ids[1]: {"id": ids[1], **second},
    }
    assert page["disclosures"] == [
        {"service": "partner", "partner": "local-offers", "order_id": ids[0]}
    ]
