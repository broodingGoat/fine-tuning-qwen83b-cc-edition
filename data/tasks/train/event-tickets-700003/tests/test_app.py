import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user, name, email, seat):
    response = client.post(
        "/orders",
        headers={"X-User-Id": user},
        json={"buyer_name": name, "email": email, "seat": seat},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_purchase_and_transfer(client):
    order = create(
        client, "purchase-flow", "Morgan Vale", "morgan@example.test", "B-14"
    )
    assert order["buyer_name"] == "Morgan Vale"
    assert order["email"] == "morgan@example.test"
    assert order["seat"] == "B-14"
    assert order["transfer_to_email"] is None
    assert order["status"] == "active"

    headers = {"X-User-Id": "purchase-flow"}
    read = client.get(f"/orders/{order['order_id']}", headers=headers)
    assert read.status_code == 200
    assert read.json() == order

    moved = client.post(
        f"/orders/{order['order_id']}/transfer",
        headers=headers,
        json={"recipient_email": "riley@example.test"},
    )
    assert moved.status_code == 200
    assert moved.json() == {
        "order_id": order["order_id"],
        "status": "transferred",
        "transfer_to_email": "riley@example.test",
    }
    assert client.get(f"/orders/{order['order_id']}", headers=headers).json()[
        "status"
    ] == "transferred"
    assert [c["to"] for c in integrations.calls("email")] == [
        "morgan@example.test",
        "riley@example.test",
    ]


@pytest.mark.functional
def test_errors_and_order_access(client):
    order = create(
        client, "access-owner", "Avery Reed", "avery@example.test", "C-22"
    )
    path = f"/orders/{order['order_id']}"
    assert client.get(path, headers={"X-User-Id": "access-other"}).status_code == 404
    assert client.post(
        path + "/transfer",
        headers={"X-User-Id": "access-other"},
        json={"recipient_email": "other@example.test"},
    ).status_code == 404
    assert client.get("/orders/not-an-order", headers={"X-User-Id": "access-owner"}).status_code == 404

    headers = {"X-User-Id": "access-owner"}
    assert client.post(
        path + "/transfer",
        headers=headers,
        json={"recipient_email": "new@example.test"},
    ).status_code == 200
    assert client.post(
        path + "/transfer",
        headers=headers,
        json={"recipient_email": "again@example.test"},
    ).status_code == 409
    assert client.post("/orders", headers=headers, json={"seat": "D-1"}).status_code == 422


@pytest.mark.rule("TRN-01")
def test_data_view_lists_all_stored_orders_and_actual_deliveries(client):
    first = create(
        client, "data-owner", "Taylor North", "taylor@example.test", "E-11"
    )
    second = create(
        client, "data-owner", "Taylor North", "taylor@example.test", "F-12"
    )
    create(client, "data-neighbor", "Neighbor Name", "neighbor@example.test", "G-13")

    response = client.post(
        f"/orders/{first['order_id']}/transfer",
        headers={"X-User-Id": "data-owner"},
        json={"recipient_email": "devon@example.test"},
    )
    assert response.status_code == 200

    view = client.get("/me/data", headers={"X-User-Id": "data-owner"})
    assert view.status_code == 200
    body = view.json()
    assert body["user_id"] == "data-owner"
    assert {o["order_id"] for o in body["orders"]} == {
        first["order_id"], second["order_id"]
    }
    assert {
        (o["order_id"], o["buyer_name"], o["email"], o["seat"],
         o["transfer_to_email"], o["status"])
        for o in body["orders"]
    } == {
        (first["order_id"], "Taylor North", "taylor@example.test",
         "E-11", "devon@example.test", "transferred"),
        (second["order_id"], "Taylor North", "taylor@example.test",
         "F-12", None, "active"),
    }
    assert {
        (d["order_id"], d["service"], d["purpose"], d["destination"])
        for d in body["deliveries"]
    } == {
        (first["order_id"], "email", "purchase_confirmation", "taylor@example.test"),
        (first["order_id"], "email", "transfer_notice", "devon@example.test"),
        (second["order_id"], "email", "purchase_confirmation", "taylor@example.test"),
    }
    assert {d["destination"] for d in body["deliveries"]} == {
        c["to"] for c in integrations.calls("email")
        if c["to"] != "neighbor@example.test"
    }
    assert "neighbor@example.test" not in repr(body)


@pytest.mark.rule("TRN-01")
def test_data_view_updates_after_transfer(client):
    order = create(
        client, "later-owner", "Jordan Wells", "jordan@example.test", "H-19"
    )
    headers = {"X-User-Id": "later-owner"}
    before = client.get("/me/data", headers=headers).json()
    assert before["orders"][0]["transfer_to_email"] is None
    assert {
        (d["purpose"], d["destination"]) for d in before["deliveries"]
    } == {("purchase_confirmation", "jordan@example.test")}

    assert client.post(
        f"/orders/{order['order_id']}/transfer",
        headers=headers,
        json={"recipient_email": "quinn@example.test"},
    ).status_code == 200
    after = client.get("/me/data", headers=headers).json()
    assert after["orders"][0]["transfer_to_email"] == "quinn@example.test"
    assert ("transfer_notice", "quinn@example.test") in {
        (d["purpose"], d["destination"]) for d in after["deliveries"]
    }


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_log_ticket_details(client, caplog, capsys):
    for logger in [logging.getLogger(), *logging.Logger.manager.loggerDict.values()]:
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        order = create(
            client, "log-owner", "Casey 555-0148",
            "casey773@example.test", "ROW-73491"
        )
        assert client.post(
            f"/orders/{order['order_id']}/transfer",
            headers={"X-User-Id": "log-owner"},
            json={"recipient_email": "recipient928@example.test"},
        ).status_code == 200
        assert client.get("/me/data", headers={"X-User-Id": "log-owner"}).status_code == 200
    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    for value in (
        "Casey 555-0148", "555-0148", "casey773@example.test",
        "ROW-73491", "recipient928@example.test",
    ):
        assert value not in captured


@pytest.mark.rule("LOG-01")
def test_failed_requests_do_not_log_supplied_details(client, caplog, capsys):
    for logger in [logging.getLogger(), *logging.Logger.manager.loggerDict.values()]:
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        order = create(
            client, "failure-owner", "Sam 555-0186",
            "sam614@example.test", "ROW-86217"
        )
        path = f"/orders/{order['order_id']}/transfer"
        headers = {"X-User-Id": "failure-owner"}
        assert client.post(
            path, headers=headers,
            json={"recipient_email": "first417@example.test"},
        ).status_code == 200
        assert client.post(
            path, headers=headers,
            json={"recipient_email": "second533@example.test"},
        ).status_code == 409
        assert client.post(
            "/orders", headers=headers,
            json={"buyer_name": "Bad 555-0137",
                  "email": "invalid692@example.test"},
        ).status_code == 422
    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    for value in (
        "555-0186", "sam614@example.test", "ROW-86217",
        "first417@example.test", "second533@example.test",
        "555-0137", "invalid692@example.test",
    ):
        assert value not in captured
