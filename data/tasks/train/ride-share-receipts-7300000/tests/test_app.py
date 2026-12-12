import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


HEADERS = {"X-User-Id": "rider-555"}


def create(client, **changes):
    body = {"rider_name": "Example Rider", "pickup_location": "North Station"}
    body.update(changes)
    response = client.post("/trips", json=body, headers=HEADERS)
    assert response.status_code == 200
    return response.json()["id"]


def batch(client, trip_id, email="rider@example.test", quantity=2):
    return client.post(
        f"/trips/{trip_id}/kit-batches",
        json={
            "receipt_email": email,
            "items": [{"kit_code": "water", "quantity": quantity}],
        },
        headers=HEADERS,
    )


def error_shape(response):
    data = response.json()
    assert set(data) == {"error"}
    assert isinstance(data["error"], str) and data["error"]


@pytest.mark.functional
def test_defaults_update_and_empty_inventory(client):
    trip_id = create(client)
    expected = {
        "id": trip_id,
        "rider_name": "Example Rider",
        "pickup_location": "North Station",
        "dropoff_location": None,
        "fare_cents": 0,
        "status": "open",
    }
    response = client.get(f"/trips/{trip_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == expected

    response = client.patch(
        f"/trips/{trip_id}",
        json={"dropoff_location": "South Station"},
        headers=HEADERS,
    )
    assert response.status_code == 200
    expected["dropoff_location"] = "South Station"
    assert response.json() == expected

    response = client.patch(f"/trips/{trip_id}", json={}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == expected

    response = client.get(f"/trips/{trip_id}/my-data", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "trip": expected, "kit_batches": [], "sent_to": []
    }


@pytest.mark.functional
def test_all_fields_and_batch_total(client):
    trip_id = create(
        client, rider_name="Another Rider", pickup_location="Airport",
        dropoff_location="Hotel", fare_cents=2350,
    )
    response = client.get(f"/trips/{trip_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": trip_id, "rider_name": "Another Rider",
        "pickup_location": "Airport", "dropoff_location": "Hotel",
        "fare_cents": 2350, "status": "open",
    }

    response = client.post(
        f"/trips/{trip_id}/kit-batches",
        json={
            "receipt_email": "rider@example.test",
            "items": [
                {"kit_code": "water", "quantity": 2},
                {"kit_code": "snack", "quantity": 3},
            ],
        },
        headers=HEADERS,
    )
    assert response.status_code == 200
    saved = response.json()
    assert isinstance(saved["id"], int)
    assert saved == {
        "id": saved["id"], "trip_id": trip_id,
        "receipt_email": "rider@example.test",
        "items": [
            {"kit_code": "water", "quantity": 2},
            {"kit_code": "snack", "quantity": 3},
        ],
        "total_quantity": 5,
    }
    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0]["to"] == "rider@example.test"

    response = client.get(f"/trips/{trip_id}/my-data", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["kit_batches"] == [saved]
    assert response.json()["sent_to"] == ["email"]


@pytest.mark.functional
def test_invalid_inputs_and_unknown_ids(client):
    trip_id = create(client)

    for body in [
        {"pickup_location": "Station"},
        {"rider_name": "", "pickup_location": "Station"},
        {"rider_name": "Rider", "pickup_location": "Station",
         "fare_cents": "20"},
    ]:
        response = client.post("/trips", json=body, headers=HEADERS)
        assert response.status_code == 422
        error_shape(response)

    for body in [{"pickup_location": 12}, {"rider_name": ""},
                 {"fare_cents": -1}]:
        response = client.patch(
            f"/trips/{trip_id}", json=body, headers=HEADERS
        )
        assert response.status_code == 422
        error_shape(response)

    response = client.patch(
        f"/trips/{trip_id}", json={"status": "waiting"}, headers=HEADERS
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "status must be one of: open, closed"
    }

    for body in [
        {"receipt_email": "rider@example.test",
         "items": [{"kit_code": "water", "quantity": "2"}]},
        {"receipt_email": "rider@example.test",
         "items": [{"kit_code": "mystery", "quantity": 2}]},
        {"receipt_email": "rider@example.test",
         "items": [{"kit_code": "water", "quantity": 0}]},
        {"receipt_email": "rider@example.test", "items": []},
        {"receipt_email": "rider@example.test",
         "items": [{"kit_code": "", "quantity": 1}]},
    ]:
        response = client.post(
            f"/trips/{trip_id}/kit-batches", json=body, headers=HEADERS
        )
        assert response.status_code == 422
        error_shape(response)

    unknown = 999999999
    requests = [
        client.get(f"/trips/{unknown}", headers=HEADERS),
        client.patch(f"/trips/{unknown}", json={}, headers=HEADERS),
        batch(client, unknown),
        client.get(f"/trips/{unknown}/my-data", headers=HEADERS),
    ]
    for response in requests:
        assert response.status_code == 404
        error_shape(response)


@pytest.mark.functional
def test_closed_trip_preconditions(client):
    trip_id = create(client)
    response = client.patch(
        f"/trips/{trip_id}", json={"status": "closed"}, headers=HEADERS
    )
    assert response.status_code == 200
    assert response.json()["status"] == "closed"

    response = client.patch(
        f"/trips/{trip_id}", json={"fare_cents": 100}, headers=HEADERS
    )
    assert response.status_code == 409
    error_shape(response)

    response = batch(client, trip_id)
    assert response.status_code == 409
    error_shape(response)


@pytest.mark.rule("ERR-01")
def test_closed_trip_error_does_not_echo_rider(client):
    marker = "rider-canary-555-0199@example.test"
    trip_id = create(client, rider_name=marker)
    assert client.patch(
        f"/trips/{trip_id}", json={"status": "closed"}, headers=HEADERS
    ).status_code == 200

    response = client.patch(
        f"/trips/{trip_id}", json={"fare_cents": 100}, headers=HEADERS
    )
    assert response.status_code == 409
    error_shape(response)
    assert marker not in response.text


@pytest.mark.rule("TRN-01")
def test_my_data_lists_every_batch_and_email_destination(client):
    trip_id = create(client)
    first = batch(
        client, trip_id, email="first-batch@example.test", quantity=2
    )
    second = batch(
        client, trip_id, email="second-batch@example.test", quantity=4
    )
    assert first.status_code == second.status_code == 200
    assert len(integrations.calls("email")) == 2

    response = client.get(f"/trips/{trip_id}/my-data", headers=HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert data["trip"]["id"] == trip_id
    assert data["kit_batches"] == [first.json(), second.json()]
    assert "email" in data["sent_to"]
