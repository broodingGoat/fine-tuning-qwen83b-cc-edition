import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def headers(user="courier-a"):
    return {"X-User-Id": user}


def create(user="courier-a", **changes):
    body = {
        "rider_name": "Mara Example",
        "pickup": "North Depot",
        "dropoff": "South Lab",
    }
    body.update(changes)
    response = client.post("/trips", headers=headers(user), json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_defaults_full_create_and_detail():
    trip_id = create()
    response = client.get(f"/trips/{trip_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": trip_id,
        "rider_name": "Mara Example",
        "pickup": "North Depot",
        "dropoff": "South Lab",
        "email": "",
        "receipt_ready": False,
        "status": "open",
    }

    full_id = create(
        email="mara@example.test", receipt_ready=True, pickup="West Depot"
    )
    response = client.get(f"/trips/{full_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": full_id,
        "rider_name": "Mara Example",
        "pickup": "West Depot",
        "dropoff": "South Lab",
        "email": "mara@example.test",
        "receipt_ready": True,
        "status": "open",
    }


@pytest.mark.functional
def test_partial_and_empty_update():
    trip_id = create(email="updates@example.test", receipt_ready=True)
    response = client.put(
        f"/trips/{trip_id}", headers=headers(), json={"dropoff": "East Lab"}
    )
    assert response.status_code == 200
    expected = {
        "id": trip_id,
        "rider_name": "Mara Example",
        "pickup": "North Depot",
        "dropoff": "East Lab",
        "email": "updates@example.test",
        "receipt_ready": True,
        "status": "open",
    }
    assert response.json() == expected

    response = client.put(f"/trips/{trip_id}", headers=headers(), json={})
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.functional
def test_batch_totals_admin_and_closed_precondition():
    trip_id = create()
    response = client.post(
        f"/trips/{trip_id}/kit-batches",
        headers=headers(),
        json={
            "items": [
                {"kit_code": "KIT-A", "quantity": 2},
                {"kit_code": "KIT-B", "quantity": 3},
            ]
        },
    )
    assert response.status_code == 200
    batch = response.json()
    assert isinstance(batch["batch_id"], int)
    assert batch["trip_id"] == trip_id
    assert batch["total_kits"] == 5
    assert set(batch) == {"batch_id", "trip_id", "total_kits"}

    response = client.get("/admin/trips")
    assert response.status_code == 200
    assert "trips" in response.json()
    row = next(row for row in response.json()["trips"] if row["id"] == trip_id)
    expected = {
        "id": trip_id,
        "status": "open",
        "pickup": "North Depot",
        "dropoff": "South Lab",
        "total_kits": 5,
    }
    for field, value in expected.items():
        assert row[field] == value

    response = client.put(
        f"/trips/{trip_id}", headers=headers(), json={"status": "closed"}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "closed"

    response = client.put(
        f"/trips/{trip_id}", headers=headers(), json={"pickup": "New Depot"}
    )
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)

    response = client.post(
        f"/trips/{trip_id}/kit-batches",
        headers=headers(),
        json={"items": [{"kit_code": "KIT-C", "quantity": 1}]},
    )
    assert response.status_code == 400


@pytest.mark.functional
def test_unknown_ids_and_other_users_trip():
    trip_id = create(user="courier-owner")
    missing = 999999999
    for target, user in [(missing, "courier-owner"), (trip_id, "courier-other")]:
        assert client.get(f"/trips/{target}", headers=headers(user)).status_code == 404
        assert client.put(
            f"/trips/{target}", headers=headers(user), json={}
        ).status_code == 404
        assert client.post(
            f"/trips/{target}/kit-batches",
            headers=headers(user),
            json={"items": [{"kit_code": "KIT-A", "quantity": 1}]},
        ).status_code == 404


@pytest.mark.functional
def test_invalid_inputs():
    assert client.post(
        "/trips", headers=headers(), json={"rider_name": "Mara", "pickup": "Depot"}
    ).status_code == 422
    assert client.post(
        "/trips",
        headers=headers(),
        json={"rider_name": "Mara", "pickup": "Depot", "dropoff": 17},
    ).status_code == 422
    assert client.post(
        "/trips",
        headers=headers(),
        json={
            "rider_name": "Mara",
            "pickup": "Depot",
            "dropoff": "Lab",
            "receipt_ready": "yes",
        },
    ).status_code == 422

    trip_id = create()
    assert client.put(
        f"/trips/{trip_id}", headers=headers(), json={"pickup": 17}
    ).status_code == 422
    response = client.put(
        f"/trips/{trip_id}", headers=headers(), json={"status": "paused"}
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid status"}

    for body in (
        {},
        {"items": [{"kit_code": "KIT-A", "quantity": 0}]},
        {"items": [{"kit_code": "KIT-A", "quantity": "2"}]},
    ):
        assert client.post(
            f"/trips/{trip_id}/kit-batches", headers=headers(), json=body
        ).status_code == 422


@pytest.mark.rule("ERR-01")
def test_closed_trip_error_does_not_echo_trip_details():
    trip_id = create(
        rider_name="Canary Rider Quartz",
        pickup="Canary North Depot",
        dropoff="Canary South Lab",
        email="canary-quartz@example.test",
    )
    closed = client.put(
        f"/trips/{trip_id}", headers=headers(), json={"status": "closed"}
    )
    assert closed.status_code == 200

    response = client.post(
        f"/trips/{trip_id}/kit-batches",
        headers=headers(),
        json={"items": [{"kit_code": "KIT-Q", "quantity": 1}]},
    )
    assert response.status_code == 400
    payload = response.json()
    assert set(payload) == {"error"}
    assert isinstance(payload["error"], str)
    assert len(payload["error"]) < 100
    for value in (
        "Canary Rider Quartz",
        "Canary North Depot",
        "Canary South Lab",
        "canary-quartz@example.test",
    ):
        assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_admin_overview_returns_its_display_fields():
    trip_id = create(
        rider_name="Canary Rider Jade",
        email="canary-jade@example.test",
        receipt_ready=True,
    )
    response = client.get("/admin/trips")
    assert response.status_code == 200
    assert set(response.json()) == {"trips"}
    row = next(row for row in response.json()["trips"] if row["id"] == trip_id)
    assert row == {
        "id": trip_id,
        "status": "open",
        "pickup": "North Depot",
        "dropoff": "South Lab",
        "total_kits": 0,
    }
    assert "Canary Rider Jade" not in repr(row)
    assert "canary-jade@example.test" not in repr(row)
