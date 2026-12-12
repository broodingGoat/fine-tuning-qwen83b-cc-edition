import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
sequence = itertools.count()


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def details():
    n = next(sequence)
    return {
        "rider_name": f"Example Rider {n}",
        "pickup": "North Station",
        "dropoff": "Market Square",
        "email": f"rider{n}@example.test",
        "delivery_address": f"{n + 100} Example Lane, Sample City",
        "receipt_style": "itemized",
    }


def headers():
    return {"X-User-Id": f"caller-{next(sequence)}"}


def create(data=None, user=None):
    return client.post(
        "/receipts",
        json=data if data is not None else details(),
        headers=user or headers(),
    )


@pytest.mark.functional
def test_route_successes_and_service_arguments():
    user = headers()
    data = details()
    made = create(data, user)
    assert made.status_code == 200
    assert set(made.json()) == {"id"}
    rid = made.json()["id"]

    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "receipt_booked"
    assert analytics[0]["properties"]["id"] == rid
    assert analytics[0]["properties"]["count"] == 1

    shown = client.get(f"/receipts/{rid}", headers=user)
    assert shown.status_code == 200
    for field, value in {
        "id": rid,
        "rider_name": data["rider_name"],
        "pickup": data["pickup"],
        "dropoff": data["dropoff"],
        "receipt_style": data["receipt_style"],
        "status": "pending",
    }.items():
        assert shown.json()[field] == value

    sent = client.post(f"/receipts/{rid}/dispatch", json={}, headers=user)
    assert sent.status_code == 200
    assert sent.json() == {"id": rid, "status": "dispatched"}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "receipt_dispatch",
            "data": {"id": rid, "delivery_address": data["delivery_address"]},
        }
    ]
    assert client.get(f"/receipts/{rid}", headers=user).json()["status"] == "dispatched"


@pytest.mark.functional
def test_unknown_id_and_bad_inputs():
    user = headers()
    for response in (
        client.get("/receipts/999999999", headers=user),
        client.post("/receipts/999999999/dispatch", json={}, headers=user),
    ):
        assert response.status_code == 404
        assert set(response.json()) == {"error"}

    missing = details()
    del missing["email"]
    response = create(missing, user)
    assert response.status_code == 400
    assert set(response.json()) == {"error"}

    wrong_type = details()
    wrong_type["pickup"] = 123
    assert create(wrong_type, user).status_code == 400
    assert create([], user).status_code == 400

    invalid = details()
    invalid["receipt_style"] = "deluxe"
    response = create(invalid, user)
    assert response.status_code == 400
    assert response.json() == {
        "error": "receipt_style must be one of: standard, itemized"
    }

    rid = create(details(), user).json()["id"]
    response = client.post(f"/receipts/{rid}/dispatch", json=[], headers=user)
    assert response.status_code == 400
    assert set(response.json()) == {"error"}


@pytest.mark.functional
def test_dispatch_precondition():
    user = headers()
    rid = create(details(), user).json()["id"]
    assert client.post(f"/receipts/{rid}/dispatch", json={}, headers=user).status_code == 200
    again = client.post(f"/receipts/{rid}/dispatch", json={}, headers=user)
    assert again.status_code == 409
    assert set(again.json()) == {"error"}


@pytest.mark.rule("PUR-01")
def test_outside_services_get_their_listed_payloads_even_on_errors_and_retries():
    user = headers()
    data = details()
    rid = create(data, user).json()["id"]

    bad = details()
    bad["receipt_style"] = "not-a-style"
    assert create(bad, user).status_code == 400
    assert client.post("/receipts/999999999/dispatch", json={}, headers=user).status_code == 404
    assert client.post(f"/receipts/{rid}/dispatch", json={}, headers=user).status_code == 200
    assert client.post(f"/receipts/{rid}/dispatch", json={}, headers=user).status_code == 409

    assert integrations.CALLS == [
        {
            "service": "analytics",
            "event": "receipt_booked",
            "properties": {"id": rid, "count": 1},
        },
        {
            "service": "partner",
            "partner": "receipt_dispatch",
            "data": {"id": rid, "delivery_address": data["delivery_address"]},
        },
    ]
    assert data["email"] not in repr(integrations.CALLS)
    assert data["rider_name"] not in repr(integrations.CALLS)


@pytest.mark.rule("MIN-01")
def test_receipt_view_excludes_contact_and_delivery_details():
    user = headers()
    data = details()
    rid = create(data, user).json()["id"]
    response = client.get(f"/receipts/{rid}", headers=user)
    assert response.status_code == 200
    assert set(response.json()) == {
        "id", "rider_name", "pickup", "dropoff", "receipt_style", "status"
    }
    assert data["email"] not in response.text
    assert data["delivery_address"] not in response.text
