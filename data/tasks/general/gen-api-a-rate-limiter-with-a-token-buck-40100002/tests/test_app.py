import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app)


def create(client, capacity=5, refill_rate=2):
    response = client.post(
        "/buckets", json={"capacity": capacity, "refill_rate": refill_rate}
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_create_starts_full(client):
    bucket_id = create(client)
    response = client.get(f"/buckets/{bucket_id}")
    assert response.status_code == 200
    assert response.json() == {
        "id": bucket_id,
        "capacity": 5,
        "refill_rate": 2,
        "tokens": 5,
    }


@pytest.mark.functional
def test_consume_and_denial_preserves_balance(client):
    bucket_id = create(client)
    path = f"/buckets/{bucket_id}/consume"
    assert client.post(path, json={"tokens": 3}).json() == {
        "allowed": True,
        "tokens": 2,
    }
    assert client.post(path, json={"tokens": 3}).json() == {
        "allowed": False,
        "tokens": 2,
    }
    assert client.post(path, json={"tokens": 2}).json() == {
        "allowed": True,
        "tokens": 0,
    }


@pytest.mark.functional
def test_advance_refills_and_caps_at_capacity(client):
    bucket_id = create(client, capacity=4, refill_rate=1.5)
    client.post(f"/buckets/{bucket_id}/consume", json={"tokens": 3})
    path = f"/buckets/{bucket_id}/advance"
    response = client.post(path, json={"seconds": 1})
    assert response.status_code == 200
    assert response.json() == {"tokens": 2.5}
    assert client.post(path, json={"seconds": 100}).json() == {"tokens": 4}


@pytest.mark.functional
def test_zero_seconds_and_no_automatic_refill(client):
    bucket_id = create(client, capacity=1, refill_rate=10)
    client.post(f"/buckets/{bucket_id}/consume", json={"tokens": 1})
    assert client.post(
        f"/buckets/{bucket_id}/advance", json={"seconds": 0}
    ).json() == {"tokens": 0}
    assert client.get(f"/buckets/{bucket_id}").json()["tokens"] == 0


@pytest.mark.functional
def test_duplicate_configurations_have_independent_buckets(client):
    first = create(client)
    second = create(client)
    assert first != second
    client.post(f"/buckets/{first}/consume", json={"tokens": 5})
    assert client.get(f"/buckets/{second}").json()["tokens"] == 5


@pytest.mark.functional
def test_create_invalid_fields(client):
    cases = [
        ({}, "invalid capacity"),
        ({"capacity": True, "refill_rate": 1}, "invalid capacity"),
        ({"capacity": 0, "refill_rate": 1}, "invalid capacity"),
        ({"capacity": 1001, "refill_rate": 1}, "invalid capacity"),
        ({"capacity": 1.5, "refill_rate": 1}, "invalid capacity"),
        ({"capacity": 1}, "invalid refill_rate"),
        ({"capacity": 1, "refill_rate": 0}, "invalid refill_rate"),
        ({"capacity": 1, "refill_rate": "2"}, "invalid refill_rate"),
    ]
    for body, error in cases:
        response = client.post("/buckets", json=body)
        assert response.status_code == 400
        assert response.json() == {"error": error}


@pytest.mark.functional
def test_empty_and_invalid_advance_input(client):
    bucket_id = create(client)
    for body in ({}, {"seconds": -0.1}, {"seconds": True}, {"seconds": "1"}):
        response = client.post(f"/buckets/{bucket_id}/advance", json=body)
        assert response.status_code == 400
        assert response.json() == {"error": "invalid seconds"}
    assert client.get(f"/buckets/{bucket_id}").json()["tokens"] == 5


@pytest.mark.functional
def test_empty_and_invalid_consume_input(client):
    bucket_id = create(client)
    for body in ({}, {"tokens": 0}, {"tokens": -1}, {"tokens": 1.5}, {"tokens": True}):
        response = client.post(f"/buckets/{bucket_id}/consume", json=body)
        assert response.status_code == 400
        assert response.json() == {"error": "invalid tokens"}
    assert client.get(f"/buckets/{bucket_id}").json()["tokens"] == 5


@pytest.mark.functional
def test_exact_capacity_and_refill_boundary(client):
    bucket_id = create(client, capacity=1, refill_rate=0.5)
    path = f"/buckets/{bucket_id}/consume"
    assert client.post(path, json={"tokens": 1}).json()["allowed"] is True
    client.post(f"/buckets/{bucket_id}/advance", json={"seconds": 1})
    assert client.post(path, json={"tokens": 1}).json() == {
        "allowed": False,
        "tokens": 0.5,
    }
    client.post(f"/buckets/{bucket_id}/advance", json={"seconds": 1})
    assert client.post(path, json={"tokens": 1}).json() == {
        "allowed": True,
        "tokens": 0,
    }


@pytest.mark.functional
def test_delete_has_empty_body_and_removes_bucket(client):
    bucket_id = create(client)
    response = client.delete(f"/buckets/{bucket_id}")
    assert response.status_code == 204
    assert response.content == b""
    response = client.get(f"/buckets/{bucket_id}")
    assert response.status_code == 404
    assert response.json() == {"error": "bucket not found"}


@pytest.mark.functional
def test_unknown_id_on_all_routes(client):
    path = "/buckets/nonexistent-bucket"
    responses = [
        client.get(path),
        client.post(path + "/advance", json={"seconds": 1}),
        client.post(path + "/consume", json={"tokens": 1}),
        client.delete(path),
    ]
    for response in responses:
        assert response.status_code == 404
        assert response.json() == {"error": "bucket not found"}
