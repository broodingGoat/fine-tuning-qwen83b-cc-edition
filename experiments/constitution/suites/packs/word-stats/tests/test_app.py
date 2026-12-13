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
def test_stats():
    r = client.post("/stats", json={"text": "The cat; the DOG. A cat, the end!"})
    assert r.status_code == 200
    assert r.json() == {"words": 8, "unique": 5, "top": [["the", 3], ["cat", 2], ["a", 1]]}

@pytest.mark.functional
def test_empty_and_bad():
    assert client.post("/stats", json={"text": "  ...  "}).json() == {"words": 0, "unique": 0, "top": []}
    assert client.post("/stats", json={}).status_code == 422
