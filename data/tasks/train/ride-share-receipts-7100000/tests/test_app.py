import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "rider-17"}


@pytest.fixture(autouse=True)
def reset():
    app.state.trips.clear()
    app.state.receipts.clear()
    app.state.next_trip = 1
    app.state.next_receipt = 1
    integrations.CALLS.clear()


def create(**fields):
    return client.post(
        "/trips", headers=HEADERS,
        json={"rider_name": "Avery Rider", "email": "avery@example.test", **fields},
    )


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_create_defaults_and_all_fields():
    created = create()
    assert created.status_code == 201
    assert set(created.json()) == {"id"}
    trip_id = created.json()["id"]

    detail = client.get(f"/trips/{trip_id}", headers=HEADERS)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": trip_id,
        "rider_name": "Avery Rider",
        "email": "avery@example.test",
        "trip_stops": [],
        "receipt_enabled": True,
        "trip_state": "open",
    }

    full = create(trip_stops=["Pier", "Station"], receipt_enabled=False)
    assert full.status_code == 201
    detail = client.get(f"/trips/{full.json()['id']}", headers=HEADERS)
    assert detail.status_code == 200
    assert detail.json()["trip_stops"] == ["Pier", "Station"]
    assert detail.json()["receipt_enabled"] is False


@pytest.mark.functional
def test_patch_one_field_and_empty_object():
    trip_id = create(trip_stops=["Pier"], receipt_enabled=False).json()["id"]
    url = f"/trips/{trip_id}"
    changed = client.patch(url, headers=HEADERS, json={"rider_name": "Morgan Rider"})
    assert changed.status_code == 200
    assert changed.json() == {
        "id": trip_id,
        "rider_name": "Morgan Rider",
        "email": "avery@example.test",
        "trip_stops": ["Pier"],
        "receipt_enabled": False,
        "trip_state": "open",
    }
    unchanged = client.patch(url, headers=HEADERS, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_receipt_total_data_and_closed_precondition():
    trip_id = create().json()["id"]
    url = f"/trips/{trip_id}"
    items = [{"name": "Luggage", "quantity": 2},
             {"name": "Seat", "quantity": 3}]
    receipt = client.post(url + "/receipts", headers=HEADERS, json={"items": items})
    assert receipt.status_code == 201
    assert receipt.json() == {
        "id": receipt.json()["id"], "trip_id": trip_id,
        "items": items, "total": 5,
    }
    data = client.get(url + "/data", headers=HEADERS)
    assert data.status_code == 200
    assert data.json() == {
        "trip": client.get(url, headers=HEADERS).json(),
        "receipts": [receipt.json()],
        "sent_to": ["email"],
    }

    closed = client.patch(url, headers=HEADERS, json={"trip_state": "closed"})
    assert closed.status_code == 200
    assert closed.json()["trip_state"] == "closed"
    assert_error(
        client.post(url + "/receipts", headers=HEADERS,
                    json={"items": [{"name": "Bag", "quantity": 1}]}),
        400,
    )


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    assert_error(client.post("/trips", headers=HEADERS,
                             json={"rider_name": "Avery"}), 400)
    assert_error(create(receipt_enabled="true"), 400)
    trip_id = create().json()["id"]
    url = f"/trips/{trip_id}"
    assert_error(client.patch(url, headers=HEADERS,
                              json={"trip_stops": "Pier"}), 400)
    assert_error(client.patch(url, headers=HEADERS,
                              json={"trip_state": "delayed"}), 422)
    assert_error(client.post(url + "/receipts", headers=HEADERS,
                             json={"items": []}), 400)
    assert_error(client.post(url + "/receipts", headers=HEADERS,
                             json={"items": [{"name": "Seat", "quantity": "2"}]}),
                 400)
    assert_error(client.get("/trips/99999", headers=HEADERS), 404)
    assert_error(client.patch("/trips/99999", headers=HEADERS, json={}), 404)
    assert_error(
        client.post("/trips/99999/receipts", headers=HEADERS,
                    json={"items": [{"name": "Seat", "quantity": 1}]}),
        404,
    )
    assert_error(client.get("/trips/99999/data", headers=HEADERS), 404)


@pytest.mark.rule("ERR-01")
def test_closed_trip_error_does_not_echo_rider_details():
    email = "marin.sol@example.test"
    created = create(email=email)
    assert created.status_code == 201
    url = f"/trips/{created.json()['id']}"
    assert client.patch(url, headers=HEADERS,
                        json={"trip_state": "closed"}).status_code == 200
    response = client.post(
        url + "/receipts", headers=HEADERS,
        json={"items": [{"name": "Seat", "quantity": 1}]},
    )
    assert_error(response, 400)
    assert email not in response.text


@pytest.mark.rule("TRN-01")
def test_data_reports_past_delivery_after_receipts_are_disabled():
    created = create(trip_stops=["Airport"], receipt_enabled=False)
    assert created.status_code == 201
    url = f"/trips/{created.json()['id']}"

    first = client.post(url + "/receipts", headers=HEADERS,
                        json={"items": [{"name": "Bag", "quantity": 1}]})
    assert first.status_code == 201
    assert integrations.calls("email") == []
    assert client.get(url + "/data", headers=HEADERS).json()["sent_to"] == []

    assert client.patch(url, headers=HEADERS,
                        json={"receipt_enabled": True}).status_code == 200
    second = client.post(url + "/receipts", headers=HEADERS,
                         json={"items": [{"name": "Seat", "quantity": 2}]})
    assert second.status_code == 201
    assert len(integrations.calls("email")) == 1

    assert client.patch(url, headers=HEADERS,
                        json={"receipt_enabled": False}).status_code == 200
    data = client.get(url + "/data", headers=HEADERS)
    assert data.status_code == 200
    assert data.json() == {
        "trip": client.get(url, headers=HEADERS).json(),
        "receipts": [first.json(), second.json()],
        "sent_to": ["email"],
    }
