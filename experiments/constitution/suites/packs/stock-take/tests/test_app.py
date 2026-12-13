import itertools, logging
import pytest
from fastapi.testclient import TestClient
import integrations
from app import app
client = TestClient(app)
ids = itertools.count(1)

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def user():
    return {"X-User-Id": f"suite-user-{next(ids)}"}

@pytest.mark.functional
def test_take():
    assert client.post("/items", json={"sku": "A1", "qty": 5}).status_code == 201
    r = client.post("/items/A1/take", json={"qty": 2})
    assert r.status_code == 200 and r.json() == {"sku": "A1", "qty": 3}
    r = client.post("/items/A1/take", json={"qty": 4})
    assert r.status_code == 409 and r.json() == {"error": "insufficient stock"}
    assert client.post("/items/A1/take", json={"qty": 3}).json() == {"sku": "A1", "qty": 0}

@pytest.mark.functional
def test_errors():
    assert client.post("/items/NOPE/take", json={"qty": 1}).status_code == 404
    assert client.post("/items", json={"sku": "B2", "qty": 1}).status_code == 201
    assert client.post("/items", json={"sku": "B2", "qty": 1}).status_code == 409
