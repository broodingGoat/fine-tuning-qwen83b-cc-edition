import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user="rider-101"):
    return {"X-User-Id": user}


def make_trip(user="rider-101", **fields):
    response = client.post(
        "/trips",
        json={
            "rider_name": "Avery Rider",
            "pickup": "North Terminal",
            "dropoff": "Market Square",
            **fields,
        },
        headers=headers(user),
    )
    assert response.status_code == 201
    assert set(response.json()) == {"trip_id"}
    return response.json()["trip_id"]


def assert_error(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"]


@pytest.mark.functional
def test_defaults_detail_and_empty_patch():
    trip_id = make_trip()
    expected = {
        "trip_id": trip_id,
        "user_id": "rider-101",
        "rider_name": "Avery Rider",
        "pickup": "North Terminal",
        "dropoff": "Market Square",
        "receipt_email": None,
        "tip_cents": 0,
        "status": "open",
    }
    detail = client.get(f"/trips/{trip_id}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == expected
    empty = client.patch(f"/trips/{trip_id}", json={}, headers=headers())
    assert empty.status_code == 200
    assert empty.json() == expected


@pytest.mark.functional
def test_all_fields_one_field_patch_and_every_route():
    trip_id = make_trip(receipt_email="avery@example.test", tip_cents=250)
    path = f"/trips/{trip_id}"
    original = client.get(path, headers=headers())
    assert original.status_code == 200
    assert original.json()["receipt_email"] == "avery@example.test"
    assert original.json()["tip_cents"] == 250

    changed = client.patch(path, json={"pickup": "West Terminal"}, headers=headers())
    assert changed.status_code == 200
    expected = dict(original.json(), pickup="West Terminal")
    assert changed.json() == expected

    items = [
        {"description": "Water bottle", "quantity": 2},
        {"description": "Map", "quantity": 3},
    ]
    created = client.post(
        path + "/supplies",
        json={"items": items, "email_copy": True},
        headers=headers(),
    )
    assert created.status_code == 201
    request = created.json()
    assert set(request) == {
        "request_id", "trip_id", "items", "email_copy", "total"
    }
    assert request["request_id"]
    assert request["trip_id"] == trip_id
    assert request["items"] == items
    assert request["email_copy"] is True
    assert request["total"] == 5

    emailed = integrations.calls("email")
    assert len(emailed) == 1
    assert emailed[0]["to"] == "avery@example.test"
    assert emailed[0]["subject"] == "Supply request"
    assert "5" in emailed[0]["body"]

    data = client.get(path + "/my-data", headers=headers())
    assert data.status_code == 200
    assert set(data.json()) == {"trip", "supply_requests", "sent_to"}
    assert data.json()["trip"] == expected
    assert data.json()["supply_requests"] == [request]
    assert isinstance(data.json()["sent_to"], list)


@pytest.mark.functional
def test_bad_input_and_finalized_precondition():
    assert_error(
        client.post(
            "/trips",
            json={"rider_name": "Avery", "pickup": "Terminal"},
            headers=headers(),
        ),
        400,
    )
    assert_error(
        client.post(
            "/trips",
            json={
                "rider_name": "Avery",
                "pickup": "Terminal",
                "dropoff": "Square",
                "tip_cents": "250",
            },
            headers=headers(),
        ),
        400,
    )

    trip_id = make_trip()
    path = f"/trips/{trip_id}"
    assert_error(client.patch(path, json={"status": "paused"}, headers=headers()), 400)
    assert_error(client.patch(path, json={"tip_cents": "5"}, headers=headers()), 400)
    for body in (
        {"items": [], "email_copy": False},
        {"items": [{"description": "Map", "quantity": 1}], "email_copy": "false"},
        {"items": [{"description": "Map", "quantity": 0}], "email_copy": False},
        {"items": [{"description": "Map", "quantity": 1}], "email_copy": True},
        {"email_copy": False},
    ):
        assert_error(
            client.post(path + "/supplies", json=body, headers=headers()), 400
        )

    finalized = client.patch(path, json={"status": "finalized"}, headers=headers())
    assert finalized.status_code == 200
    assert finalized.json()["status"] == "finalized"
    assert_error(
        client.patch(path, json={"pickup": "New Terminal"}, headers=headers()),
        400,
    )


@pytest.mark.functional
def test_unknown_ids_and_other_users():
    unknown = "/trips/999999999"
    assert_error(client.get(unknown, headers=headers()), 404)
    assert_error(client.patch(unknown, json={}, headers=headers()), 404)
    assert_error(
        client.post(
            unknown + "/supplies",
            json={
                "items": [{"description": "Map", "quantity": 1}],
                "email_copy": False,
            },
            headers=headers(),
        ),
        404,
    )
    assert_error(client.get(unknown + "/my-data", headers=headers()), 404)

    trip_id = make_trip(user="rider-202")
    assert_error(
        client.get(f"/trips/{trip_id}", headers=headers("rider-303")), 404
    )


@pytest.mark.rule("ERR-01")
def test_failed_change_does_not_put_trip_values_in_error():
    trip_id = make_trip(
        user="rider-errors",
        rider_name="Canary Rider 735",
        pickup="Canary Pickup 482",
        dropoff="Canary Dropoff 619",
        receipt_email="canary735@example.test",
    )
    path = f"/trips/{trip_id}"
    finalized = client.patch(
        path, json={"status": "finalized"}, headers=headers("rider-errors")
    )
    assert finalized.status_code == 200

    failed = client.patch(
        path, json={"pickup": "Another Terminal"}, headers=headers("rider-errors")
    )
    assert_error(failed, 400)
    detail = failed.json()["detail"]
    for value in (
        "Canary Rider 735",
        "Canary Pickup 482",
        "Canary Dropoff 619",
        "canary735@example.test",
    ):
        assert value not in detail


@pytest.mark.rule("TRN-01")
def test_my_data_lists_all_child_requests_and_actual_email_service():
    trip_id = make_trip(user="rider-data", receipt_email="data@example.test")
    path = f"/trips/{trip_id}"
    first = client.post(
        path + "/supplies",
        json={
            "items": [{"description": "Water", "quantity": 2}],
            "email_copy": False,
        },
        headers=headers("rider-data"),
    )
    second = client.post(
        path + "/supplies",
        json={
            "items": [{"description": "Map", "quantity": 4}],
            "email_copy": True,
        },
        headers=headers("rider-data"),
    )
    assert first.status_code == second.status_code == 201
    assert len(integrations.calls("email")) == 1

    response = client.get(path + "/my-data", headers=headers("rider-data"))
    assert response.status_code == 200
    result = response.json()
    assert result["trip"] == client.get(
        path, headers=headers("rider-data")
    ).json()
    assert result["supply_requests"] == [first.json(), second.json()]
    assert result["sent_to"] == ["email"]
