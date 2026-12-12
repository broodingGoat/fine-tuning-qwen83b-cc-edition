import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

pytestmark = []

client = TestClient(app)
ALICE = {"X-User-Id": "alice"}
BOB = {"X-User-Id": "bob"}


@pytest.fixture(autouse=True)
def clean_state():
    app.state.receipts.clear()
    app.state.trips.clear()
    app.state.next_receipt = 1
    app.state.next_trip = 1
    integrations.CALLS.clear()


def receipt(headers=ALICE, **fields):
    body = {"rider_name": "Example Rider", "email": "rider@example.test"}
    body.update(fields)
    response = client.post("/receipts", json=body, headers=headers)
    assert response.status_code == 200
    return response.json()["id"]


def trip(receipt_id, headers=ALICE):
    return client.post(
        f"/receipts/{receipt_id}/trips",
        headers=headers,
        json={
            "pickup": "North Station",
            "dropoff": "South Terminal",
            "fare_type": "standard",
            "items": [
                {"code": "ride", "quantity": 2, "unit_price": 125},
                {"code": "bag", "quantity": 1, "unit_price": 30},
            ],
        },
    )


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]


@pytest.mark.functional
def test_receipt_defaults_full_create_update_and_empty_update():
    rid = receipt()
    url = f"/receipts/{rid}"
    original = {
        "id": rid,
        "rider_name": "Example Rider",
        "email": "rider@example.test",
        "stops": [],
        "emailed": True,
        "status": "open",
    }
    result = client.get(url, headers=ALICE)
    assert result.status_code == 200
    assert result.json() == original

    changed = client.put(url, headers=ALICE, json={"rider_name": "New Rider"})
    assert changed.status_code == 200
    assert changed.json() == {**original, "rider_name": "New Rider"}

    unchanged = client.put(url, headers=ALICE, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()

    second = receipt(
        rider_name="Second Rider",
        email="second@example.test",
        stops=["Hotel", "Station"],
        emailed=False,
    )
    full = client.get(f"/receipts/{second}", headers=ALICE)
    assert full.status_code == 200
    assert full.json() == {
        "id": second,
        "rider_name": "Second Rider",
        "email": "second@example.test",
        "stops": ["Hotel", "Station"],
        "emailed": False,
        "status": "open",
    }


@pytest.mark.functional
def test_trip_creation_listing_detail_and_closed_precondition():
    rid = receipt()
    created = trip(rid)
    assert created.status_code == 200
    assert created.json() == {"trip_id": 1, "total": 280}

    listing = client.get(f"/receipts/{rid}/trips", headers=ALICE)
    assert listing.status_code == 200
    expected = {
        "trip_id": 1,
        "pickup": "North Station",
        "dropoff": "South Terminal",
        "fare_type": "standard",
        "items": [
            {"code": "ride", "quantity": 2, "unit_price": 125},
            {"code": "bag", "quantity": 1, "unit_price": 30},
        ],
        "total": 280,
    }
    assert listing.json() == {"trips": [expected]}
    detail = client.get(f"/receipts/{rid}/trips/1", headers=ALICE)
    assert detail.status_code == 200
    assert detail.json() == expected

    receipt_detail = client.get(f"/receipts/{rid}", headers=ALICE)
    assert receipt_detail.status_code == 200
    assert receipt_detail.json()["status"] == "closed"
    error_shape(client.put(f"/receipts/{rid}", headers=ALICE, json={"emailed": False}), 409)


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    error_shape(client.post("/receipts", headers=ALICE, json={"rider_name": "Only"}), 422)
    error_shape(
        client.post(
            "/receipts",
            headers=ALICE,
            json={"rider_name": "R", "email": "r@example.test", "emailed": "true"},
        ),
        422,
    )
    rid = receipt()
    error_shape(client.put(f"/receipts/{rid}", headers=ALICE, json={"stops": "Station"}), 422)
    error_shape(
        client.post(
            f"/receipts/{rid}/trips",
            headers=ALICE,
            json={
                "pickup": "A",
                "dropoff": "B",
                "fare_type": "standard",
                "items": [],
            },
        ),
        422,
    )
    error_shape(
        client.post(
            f"/receipts/{rid}/trips",
            headers=ALICE,
            json={
                "pickup": "A",
                "dropoff": "B",
                "fare_type": "charter",
                "items": [{"code": "ride", "quantity": 1, "unit_price": 10}],
            },
        ),
        422,
    )
    error_shape(client.get("/receipts/9999", headers=ALICE), 404)
    error_shape(client.put("/receipts/9999", headers=ALICE, json={}), 404)
    error_shape(client.get("/receipts/9999/trips", headers=ALICE), 404)
    error_shape(client.get(f"/receipts/{rid}/trips/9999", headers=ALICE), 404)
    error_shape(
        client.post(
            "/receipts/9999/trips",
            headers=ALICE,
            json={
                "pickup": "A",
                "dropoff": "B",
                "fare_type": "standard",
                "items": [{"code": "ride", "quantity": 1, "unit_price": 10}],
            },
        ),
        404,
    )


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_reach_receipt_through_any_route():
    rid = receipt(headers=ALICE, rider_name="Alice Example", email="alice@example.test")
    made = trip(rid, headers=ALICE)
    assert made.status_code == 200
    trip_id = made.json()["trip_id"]

    error_shape(client.get(f"/receipts/{rid}", headers=BOB), 404)
    error_shape(client.put(f"/receipts/{rid}", headers=BOB, json={}), 404)
    error_shape(client.get(f"/receipts/{rid}/trips", headers=BOB), 404)
    error_shape(client.get(f"/receipts/{rid}/trips/{trip_id}", headers=BOB), 404)
    error_shape(
        client.post(
            f"/receipts/{rid}/trips",
            headers=BOB,
            json={
                "pickup": "West",
                "dropoff": "East",
                "fare_type": "business",
                "items": [{"code": "ride", "quantity": 1, "unit_price": 90}],
            },
        ),
        404,
    )
    own = client.get(f"/receipts/{rid}/trips", headers=ALICE)
    assert own.status_code == 200
    assert len(own.json()["trips"]) == 1


@pytest.mark.rule("ERR-01")
def test_valid_request_failing_precondition_has_short_generic_error():
    canary = "unique-rider-731@example.test"
    rid = receipt(email=canary, rider_name="Distinct Rider 731")
    assert trip(rid).status_code == 200
    response = client.put(f"/receipts/{rid}", headers=ALICE, json={})
    error_shape(response, 409)
    message = response.json()["detail"]
    assert canary not in message
    assert "Distinct Rider 731" not in message
    assert "Traceback" not in message
    assert "Exception" not in message
