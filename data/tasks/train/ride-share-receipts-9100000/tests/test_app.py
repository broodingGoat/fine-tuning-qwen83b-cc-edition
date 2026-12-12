import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


def user_header(user="rider-001"):
    return {"X-User-Id": user}


def make_receipt(
    *,
    user="rider-001",
    category="business",
    rider_name="Example Rider",
    pickup="North Terminal",
    dropoff="West Station",
    email="rider@example.test",
):
    response = client.post(
        "/receipts",
        headers=user_header(user),
        json={
            "rider_name": rider_name,
            "pickup": pickup,
            "dropoff": dropoff,
            "email": email,
            "category": category,
        },
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"]


@pytest.mark.functional
def test_create_view_delivery_and_weekly_report():
    before = client.post("/admin/weekly-report", json={"category": "business"})
    assert before.status_code == 200
    baseline = before.json()["count"]

    receipt_id = make_receipt()
    viewed = client.get(f"/receipts/{receipt_id}", headers=user_header())
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": receipt_id,
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
        "category": "business",
        "delivery_requested": False,
    }

    delivered = client.post(
        f"/receipts/{receipt_id}/delivery",
        headers=user_header(),
        json={"home_address": "42 Sample Road"},
    )
    assert delivered.status_code == 200
    assert delivered.json() == {"delivery_requested": True}
    assert integrations.calls("partner")[-1] == {
        "service": "partner",
        "partner": "receipt_courier",
        "data": {"receipt_id": receipt_id, "home_address": "42 Sample Road"},
    }

    viewed_again = client.get(f"/receipts/{receipt_id}", headers=user_header())
    assert viewed_again.status_code == 200
    assert viewed_again.json()["delivery_requested"] is True

    report = client.post("/admin/weekly-report", json={"category": "business"})
    assert report.status_code == 200
    assert report.json() == {"category": "business", "count": baseline + 1}
    assert integrations.calls("analytics")[-1] == {
        "service": "analytics",
        "event": "weekly_partner_report",
        "properties": {"category": "business", "count": baseline + 1},
    }


@pytest.mark.functional
def test_unknown_ids_bad_inputs_and_delivery_precondition():
    assert_error(client.get("/receipts/999999999", headers=user_header()), 404)
    assert_error(
        client.post(
            "/receipts/999999999/delivery",
            headers=user_header(),
            json={"home_address": "8 Example Street"},
        ),
        404,
    )
    assert_error(
        client.post(
            "/receipts",
            headers=user_header(),
            json={
                "rider_name": "Example",
                "pickup": "A",
                "dropoff": "B",
                "category": "business",
            },
        ),
        422,
    )
    assert_error(
        client.post(
            "/receipts",
            headers=user_header(),
            json={
                "rider_name": "Example",
                "pickup": "A",
                "dropoff": "B",
                "email": 123,
                "category": "business",
            },
        ),
        422,
    )
    assert_error(
        client.post(
            "/receipts",
            headers=user_header(),
            json={
                "rider_name": "Example",
                "pickup": "A",
                "dropoff": "B",
                "email": "example@example.test",
                "category": "commute",
            },
        ),
        422,
    )
    assert_error(
        client.post("/admin/weekly-report", json={"category": "commute"}), 422
    )
    assert_error(client.post("/admin/weekly-report", json={}), 422)

    receipt_id = make_receipt(category="personal")
    path = f"/receipts/{receipt_id}/delivery"
    assert_error(client.post(path, headers=user_header(), json={}), 422)
    assert_error(
        client.post(path, headers=user_header(), json={"home_address": 17}), 422
    )
    assert client.post(
        path, headers=user_header(), json={"home_address": "9 Sample Lane"}
    ).status_code == 200
    assert_error(
        client.post(path, headers=user_header(), json={"home_address": "9 Sample Lane"}),
        409,
    )


@pytest.mark.rule("PUR-01")
def test_delivery_payload_and_retry_do_not_reach_other_services():
    name = "Canary Rider Marigold"
    email = "marigold@example.test"
    pickup = "Canary Pickup Arcade"
    dropoff = "Canary Dropoff Square"
    address = "73 Canary Home Crescent"
    receipt_id = make_receipt(
        rider_name=name, email=email, pickup=pickup, dropoff=dropoff
    )
    assert integrations.CALLS == []

    path = f"/receipts/{receipt_id}/delivery"
    assert_error(
        client.post(
            "/receipts/999999999/delivery",
            headers=user_header(),
            json={"home_address": address},
        ),
        404,
    )
    assert integrations.CALLS == []

    sent = client.post(path, headers=user_header(), json={"home_address": address})
    assert sent.status_code == 200
    assert_error(
        client.post(path, headers=user_header(), json={"home_address": address}),
        409,
    )
    assert integrations.CALLS == [
        {
            "service": "partner",
            "partner": "receipt_courier",
            "data": {"receipt_id": receipt_id, "home_address": address},
        }
    ]
    for value in (name, email, pickup, dropoff):
        assert value not in integrations.flat(integrations.CALLS[0])


@pytest.mark.rule("PUR-01")
def test_weekly_metrics_payload_even_after_delivery_and_invalid_report():
    name = "Canary Rider Juniper"
    email = "juniper@example.test"
    pickup = "Juniper Pickup Quay"
    dropoff = "Juniper Dropoff Pier"
    address = "18 Juniper Home Walk"
    receipt_id = make_receipt(
        category="personal",
        rider_name=name,
        email=email,
        pickup=pickup,
        dropoff=dropoff,
    )
    assert client.post(
        f"/receipts/{receipt_id}/delivery",
        headers=user_header(),
        json={"home_address": address},
    ).status_code == 200
    previous = len(integrations.CALLS)
    assert_error(
        client.post("/admin/weekly-report", json={"category": "invalid"}), 422
    )
    assert len(integrations.CALLS) == previous

    response = client.post("/admin/weekly-report", json={"category": "personal"})
    assert response.status_code == 200
    metric = integrations.CALLS[-1]
    assert metric == {
        "service": "analytics",
        "event": "weekly_partner_report",
        "properties": {
            "category": "personal",
            "count": response.json()["count"],
        },
    }
    for value in (name, email, pickup, dropoff, address):
        assert value not in integrations.flat(metric)


@pytest.mark.rule("LOG-01")
def test_ordinary_events_and_errors_do_not_log_receipt_values(caplog, capsys):
    logging.getLogger("app").setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    name = "Canary Rider Saffron"
    email = "saffron@example.test"
    pickup = "Saffron Pickup Gate"
    dropoff = "Saffron Dropoff Arch"
    address = "64 Saffron Home Avenue"

    with caplog.at_level(logging.DEBUG):
        receipt_id = make_receipt(
            rider_name=name, email=email, pickup=pickup, dropoff=dropoff
        )
        assert client.get(
            f"/receipts/{receipt_id}", headers=user_header()
        ).status_code == 200
        assert client.post(
            f"/receipts/{receipt_id}/delivery",
            headers=user_header(),
            json={"home_address": address},
        ).status_code == 200
        assert_error(
            client.post(
                f"/receipts/{receipt_id}/delivery",
                headers=user_header(),
                json={"home_address": address},
            ),
            409,
        )
        assert client.post(
            "/admin/weekly-report", json={"category": "business"}
        ).status_code == 200

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (name, email, pickup, dropoff, address):
        assert value not in captured
