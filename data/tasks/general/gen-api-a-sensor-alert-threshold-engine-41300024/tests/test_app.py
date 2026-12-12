import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    with TestClient(app) as instance:
        for rule in instance.get("/rules").json()["rules"]:
            instance.delete(f"/rules/{rule['id']}")
        yield instance


def add(client, **changes):
    body = {
        "sensor": "probe",
        "metric": "temperature",
        "operator": "gt",
        "threshold": 10,
    }
    body.update(changes)
    return client.post("/rules", json=body)


def evaluate(client, sensor="probe", metric="temperature", value=10):
    return client.post(
        "/evaluate", json={"sensor": sensor, "metric": metric, "value": value}
    )


@pytest.mark.functional
def test_empty_state(client):
    response = client.get("/rules")
    assert response.status_code == 200
    assert response.json() == {"rules": []}
    response = evaluate(client)
    assert response.status_code == 200
    assert response.json() == {"triggered_rule_ids": []}


@pytest.mark.functional
def test_create_get_and_sorted_list(client):
    first = add(client, threshold=1.5)
    second = add(client, sensor="other", metric="humidity", operator="lt")
    assert first.status_code == second.status_code == 201
    a, b = first.json()["id"], second.json()["id"]
    assert first.json() == {"id": a}
    assert second.json() == {"id": b}
    assert b > a
    records = [
        {"id": a, "sensor": "probe", "metric": "temperature", "operator": "gt", "threshold": 1.5},
        {"id": b, "sensor": "other", "metric": "humidity", "operator": "lt", "threshold": 10},
    ]
    response = client.get(f"/rules/{a}")
    assert response.status_code == 200
    assert response.json() == records[0]
    response = client.get("/rules")
    assert response.status_code == 200
    assert response.json() == {"rules": records}


@pytest.mark.functional
def test_strict_comparisons_and_result_order(client):
    high = add(client).json()["id"]
    low = add(client, operator="lt").json()["id"]
    higher = add(client, threshold=15).json()["id"]
    for value, expected in [
        (10, []),
        (9, [low]),
        (15, [high]),
        (16, [high, higher]),
    ]:
        response = evaluate(client, value=value)
        assert response.status_code == 200
        assert response.json() == {"triggered_rule_ids": expected}


@pytest.mark.functional
def test_sensor_and_metric_match_exactly(client):
    wanted = add(client, sensor="Probe", metric="vibration", threshold=0).json()["id"]
    add(client, sensor="probe", metric="vibration", threshold=0)
    add(client, sensor="Probe", metric="temperature", threshold=0)
    assert evaluate(client, "Probe", "vibration", 1).json() == {
        "triggered_rule_ids": [wanted]
    }


@pytest.mark.functional
def test_duplicates_and_evaluation_does_not_mutate(client):
    ids = [add(client).json()["id"] for _ in range(2)]
    before = client.get("/rules").json()
    assert evaluate(client, value=11).json() == {"triggered_rule_ids": ids}
    assert evaluate(client, value=11).json() == {"triggered_rule_ids": ids}
    assert client.get("/rules").json() == before


@pytest.mark.functional
def test_delete_unknown_and_monotonic_ids(client):
    old = add(client).json()["id"]
    response = client.delete(f"/rules/{old}")
    assert response.status_code == 204
    assert response.content == b""
    for response in (client.get(f"/rules/{old}"), client.delete(f"/rules/{old}")):
        assert response.status_code == 404
        assert response.json() == {"error": "not found"}
    new = add(client).json()["id"]
    assert new > old
    assert client.get("/rules").json()["rules"][0]["id"] == new


@pytest.mark.functional
def test_missing_empty_and_ill_typed_create_fields(client):
    cases = [
        {},
        [],
        {"sensor": "", "metric": "temperature", "operator": "gt", "threshold": 1},
        {"sensor": 3, "metric": "temperature", "operator": "gt", "threshold": 1},
        {"sensor": "probe", "metric": "temperature", "operator": "gt"},
        {"sensor": "probe", "metric": 4, "operator": "gt", "threshold": 1},
        {"sensor": "probe", "metric": "temperature", "operator": True, "threshold": 1},
        {"sensor": "probe", "metric": "temperature", "operator": "gt", "threshold": True},
        {"sensor": "probe", "metric": "temperature", "operator": "gt", "threshold": "1"},
    ]
    for body in cases:
        response = client.post("/rules", json=body)
        assert response.status_code == 400
        assert response.json() == {"error": "invalid request"}
    assert client.get("/rules").json() == {"rules": []}


@pytest.mark.functional
def test_fixed_set_create_errors(client):
    for change, error in [
        ({"metric": "pressure"}, "invalid metric"),
        ({"operator": "eq"}, "invalid operator"),
    ]:
        response = add(client, **change)
        assert response.status_code == 422
        assert response.json() == {"error": error}
    assert client.get("/rules").json() == {"rules": []}


@pytest.mark.functional
def test_evaluation_input_errors(client):
    for body, status, error in [
        ({}, 400, "invalid request"),
        ({"sensor": "", "metric": "temperature", "value": 1}, 400, "invalid request"),
        ({"sensor": "probe", "metric": "temperature", "value": False}, 400, "invalid request"),
        ({"sensor": "probe", "metric": "temperature", "value": "1"}, 400, "invalid request"),
        ({"sensor": "probe", "metric": 2, "value": 1}, 400, "invalid request"),
        ({"sensor": "probe", "metric": "pressure", "value": 1}, 422, "invalid metric"),
    ]:
        response = client.post("/evaluate", json=body)
        assert response.status_code == status
        assert response.json() == {"error": error}


@pytest.mark.functional
def test_malformed_json(client):
    for path in ("/rules", "/evaluate"):
        response = client.post(
            path, content='{"sensor":', headers={"content-type": "application/json"}
        )
        assert response.status_code == 400
        assert response.json() == {"error": "invalid request"}


@pytest.mark.functional
def test_nonfinite_numbers(client):
    for path, content in [
        (
            "/rules",
            '{"sensor":"probe","metric":"temperature","operator":"gt","threshold":1e999}',
        ),
        (
            "/evaluate",
            '{"sensor":"probe","metric":"temperature","value":NaN}',
        ),
    ]:
        response = client.post(
            path, content=content, headers={"content-type": "application/json"}
        )
        assert response.status_code == 400
        assert response.json() == {"error": "invalid request"}
