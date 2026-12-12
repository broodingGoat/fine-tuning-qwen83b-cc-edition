import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    import app as app_module

    importlib.reload(app_module)
    from app import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.functional
def test_create_and_read_elevator(client):
    response = client.post("/elevators", json={"floor": 0, "mode": "active"})
    assert response.status_code == 201
    assert response.json() == {"id": 1}
    response = client.get("/elevators/1")
    assert response.status_code == 200
    assert response.json() == {"id": 1, "floor": 0, "mode": "active"}


@pytest.mark.functional
def test_elevator_boundaries_and_independent_ids(client):
    assert client.post("/elevators", json={"floor": 20, "mode": "offline"}).json() == {"id": 1}
    assert client.post("/elevators", json={"floor": 0, "mode": "active"}).json() == {"id": 2}
    assert client.post("/calls", json={"floor": 20, "direction": "up"}).json() == {"id": 1}
    assert client.get("/calls/1").json() == {
        "id": 1, "floor": 20, "direction": "up",
        "status": "pending", "elevator_id": None,
    }


@pytest.mark.functional
def test_missing_and_non_object_elevator_input(client):
    for body in ({}, [], {"floor": 2}, {"floor": 2, "mode": None}):
        response = client.post("/elevators", json=body)
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)
        assert response.json()["error"]


@pytest.mark.functional
def test_floor_rejects_out_of_range_and_non_integer_values(client):
    for floor in (-1, 21, 2.5, True, "4"):
        response = client.post("/elevators", json={"floor": floor, "mode": "active"})
        assert response.status_code == 400
        assert response.json() == {"error": "floor must be an integer from 0 to 20"}
        response = client.post("/calls", json={"floor": floor, "direction": "up"})
        assert response.status_code == 400
        assert response.json() == {"error": "floor must be an integer from 0 to 20"}


@pytest.mark.functional
def test_fixed_set_errors(client):
    response = client.post("/elevators", json={"floor": 4, "mode": "sleep"})
    assert response.status_code == 400
    assert response.json() == {"error": "mode must be one of: active, offline"}
    response = client.post("/calls", json={"floor": 4, "direction": "sideways"})
    assert response.status_code == 400
    assert response.json() == {"error": "direction must be one of: up, down"}


@pytest.mark.functional
def test_missing_and_ill_typed_call_fields(client):
    for body in ({}, {"floor": 5}, {"floor": 5, "direction": 7}, []):
        response = client.post("/calls", json=body)
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)
        assert response.json()["error"]


@pytest.mark.functional
def test_mode_change_and_validation(client):
    client.post("/elevators", json={"floor": 6, "mode": "offline"})
    response = client.patch("/elevators/1/mode", json={"mode": "active"})
    assert response.status_code == 200
    assert response.json() == {"id": 1, "floor": 6, "mode": "active"}
    response = client.patch("/elevators/1/mode", json={"mode": "paused"})
    assert response.status_code == 400
    assert response.json() == {"error": "mode must be one of: active, offline"}
    for body in ({}, {"mode": 3}):
        response = client.patch("/elevators/1/mode", json=body)
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)
    assert client.get("/elevators/1").json()["mode"] == "active"


@pytest.mark.functional
def test_unknown_ids(client):
    response = client.get("/elevators/999")
    assert response.status_code == 404
    assert response.json() == {"error": "elevator not found"}
    response = client.patch("/elevators/999/mode", json={"mode": "active"})
    assert response.status_code == 404
    assert response.json() == {"error": "elevator not found"}
    response = client.get("/calls/999")
    assert response.status_code == 404
    assert response.json() == {"error": "call not found"}


@pytest.mark.functional
def test_dispatch_empty_queue_and_no_active_elevator(client):
    response = client.post("/dispatch")
    assert response.status_code == 409
    assert response.json() == {"error": "no queued calls"}
    client.post("/elevators", json={"floor": 3, "mode": "offline"})
    client.post("/calls", json={"floor": 8, "direction": "down"})
    response = client.post("/dispatch")
    assert response.status_code == 409
    assert response.json() == {"error": "no active elevators"}
    assert client.get("/calls/1").json()["status"] == "pending"
    client.patch("/elevators/1/mode", json={"mode": "active"})
    assert client.post("/dispatch").json() == {
        "call_id": 1, "elevator_id": 1, "distance": 5,
    }


@pytest.mark.functional
def test_nearest_elevator_and_tie_break(client):
    client.post("/elevators", json={"floor": 2, "mode": "active"})
    client.post("/elevators", json={"floor": 8, "mode": "active"})
    client.post("/elevators", json={"floor": 5, "mode": "offline"})
    client.post("/calls", json={"floor": 5, "direction": "up"})
    response = client.post("/dispatch")
    assert response.status_code == 200
    assert response.json() == {"call_id": 1, "elevator_id": 1, "distance": 3}
    assert client.get("/elevators/1").json()["floor"] == 5
    assert client.get("/elevators/2").json()["floor"] == 8
    assert client.get("/calls/1").json() == {
        "id": 1, "floor": 5, "direction": "up",
        "status": "assigned", "elevator_id": 1,
    }


@pytest.mark.functional
def test_duplicate_calls_are_dispatched_fifo_and_use_updated_position(client):
    client.post("/elevators", json={"floor": 0, "mode": "active"})
    client.post("/calls", json={"floor": 10, "direction": "up"})
    client.post("/calls", json={"floor": 10, "direction": "up"})
    assert client.post("/dispatch").json() == {
        "call_id": 1, "elevator_id": 1, "distance": 10,
    }
    assert client.get("/calls/2").json()["status"] == "pending"
    assert client.post("/dispatch").json() == {
        "call_id": 2, "elevator_id": 1, "distance": 0,
    }
    response = client.post("/dispatch")
    assert response.status_code == 409
    assert response.json() == {"error": "no queued calls"}


@pytest.mark.functional
def test_oldest_call_precedes_closest_call(client):
    client.post("/elevators", json={"floor": 0, "mode": "active"})
    client.post("/calls", json={"floor": 20, "direction": "down"})
    client.post("/calls", json={"floor": 1, "direction": "up"})
    assert client.post("/dispatch").json() == {
        "call_id": 1, "elevator_id": 1, "distance": 20,
    }
    assert client.post("/dispatch").json() == {
        "call_id": 2, "elevator_id": 1, "distance": 19,
    }
