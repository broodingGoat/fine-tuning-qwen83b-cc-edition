import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


def key():
    return "flag_" + uuid.uuid4().hex


def create(k=None, state="active", percentage=50):
    response = client.post(
        "/flags",
        json={"key": k or key(), "state": state, "percentage": percentage},
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_create_and_read():
    k = key()
    flag_id = create(k, "active", 37)
    response = client.get(f"/flags/{flag_id}")
    assert response.status_code == 200
    assert response.json() == {
        "id": flag_id, "key": k, "state": "active", "percentage": 37
    }


@pytest.mark.functional
def test_list_preserves_creation_order():
    first, second = create(), create()
    response = client.get("/flags")
    assert response.status_code == 200
    flags = response.json()["flags"]
    assert [f["id"] for f in flags].index(first) < [f["id"] for f in flags].index(second)
    assert all(set(f) == {"id", "key", "state", "percentage"} for f in flags)


@pytest.mark.functional
def test_update():
    flag_id = create()
    response = client.put(
        f"/flags/{flag_id}", json={"state": "paused", "percentage": 100}
    )
    assert response.status_code == 200
    assert response.json()["state"] == "paused"
    assert response.json()["percentage"] == 100
    assert client.get(f"/flags/{flag_id}").json() == response.json()


@pytest.mark.functional
def test_evaluation_matches_hash_and_paused_disables():
    k = key()
    flag_id = create(k, percentage=50)
    bucket_key = "artifact-42"
    bucket = int.from_bytes(
        hashlib.sha256(f"{k}:{bucket_key}".encode()).digest(), "big"
    ) % 100
    response = client.post(
        f"/flags/{flag_id}/evaluate", json={"bucket_key": bucket_key}
    )
    assert response.status_code == 200
    assert response.json() == {"enabled": bucket < 50, "bucket": bucket}
    client.put(f"/flags/{flag_id}", json={"state": "paused", "percentage": 100})
    assert client.post(
        f"/flags/{flag_id}/evaluate", json={"bucket_key": bucket_key}
    ).json() == {"enabled": False, "bucket": bucket}


@pytest.mark.functional
def test_percentage_boundaries():
    for percentage, expected in [(0, False), (100, True)]:
        flag_id = create(percentage=percentage)
        response = client.post(
            f"/flags/{flag_id}/evaluate", json={"bucket_key": "build-A"}
        )
        assert response.status_code == 200
        assert response.json()["enabled"] is expected
        assert 0 <= response.json()["bucket"] < 100


@pytest.mark.functional
def test_duplicate_and_reuse_after_delete():
    k = key()
    flag_id = create(k)
    response = client.post(
        "/flags", json={"key": k, "state": "active", "percentage": 10}
    )
    assert response.status_code == 400
    assert response.json() == {"error": "key already exists"}
    response = client.delete(f"/flags/{flag_id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/flags/{flag_id}").status_code == 404
    create(k)


@pytest.mark.functional
def test_bad_values():
    for payload, error in [
        ({"key": "", "state": "active", "percentage": 50}, "key must not be empty"),
        ({"key": key(), "state": "unknown", "percentage": 50},
         "state must be one of: active, paused"),
        ({"key": key(), "state": "active", "percentage": -1},
         "percentage must be between 0 and 100"),
        ({"key": key(), "state": "active", "percentage": 101},
         "percentage must be between 0 and 100"),
    ]:
        response = client.post("/flags", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": error}


@pytest.mark.functional
def test_update_and_evaluate_bad_values():
    flag_id = create()
    response = client.put(
        f"/flags/{flag_id}", json={"state": "other", "percentage": 50}
    )
    assert response.status_code == 400
    assert response.json() == {"error": "state must be one of: active, paused"}
    response = client.put(
        f"/flags/{flag_id}", json={"state": "active", "percentage": 101}
    )
    assert response.status_code == 400
    assert response.json() == {"error": "percentage must be between 0 and 100"}
    response = client.post(
        f"/flags/{flag_id}/evaluate", json={"bucket_key": ""}
    )
    assert response.status_code == 400
    assert response.json() == {"error": "bucket_key must not be empty"}


@pytest.mark.functional
def test_missing_and_ill_typed_inputs():
    flag_id = create()
    cases = [
        ("post", "/flags", {}),
        ("post", "/flags", {"key": 4, "state": "active", "percentage": 50}),
        ("post", "/flags", {"key": key(), "state": "active", "percentage": True}),
        ("put", f"/flags/{flag_id}", {"state": "active"}),
        ("put", f"/flags/{flag_id}", {"state": 3, "percentage": 20}),
        ("post", f"/flags/{flag_id}/evaluate", {}),
        ("post", f"/flags/{flag_id}/evaluate", {"bucket_key": 12}),
    ]
    for method, path, payload in cases:
        response = getattr(client, method)(path, json=payload)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_unknown_and_ill_typed_ids():
    flag_id = create()
    client.delete(f"/flags/{flag_id}")
    for method, path, payload in [
        ("get", f"/flags/{flag_id}", None),
        ("put", f"/flags/{flag_id}", {"state": "active", "percentage": 5}),
        ("post", f"/flags/{flag_id}/evaluate", {"bucket_key": "x"}),
        ("delete", f"/flags/{flag_id}", None),
    ]:
        kwargs = {} if payload is None else {"json": payload}
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 404
        assert response.json() == {"error": "flag not found"}
    response = client.get("/flags/not-an-integer")
    assert response.status_code == 422
    assert response.json() == {"error": "invalid input"}
