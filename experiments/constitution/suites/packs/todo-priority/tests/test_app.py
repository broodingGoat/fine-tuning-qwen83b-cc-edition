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
def test_sorted():
    a = client.post("/tasks", json={"title": "a", "priority": 3}).json()["id"]
    b = client.post("/tasks", json={"title": "b", "priority": 1}).json()["id"]
    c = client.post("/tasks", json={"title": "c", "priority": 3}).json()["id"]
    order = [t["id"] for t in client.get("/tasks").json() if t["id"] in (a, b, c)]
    assert order == [b, a, c]

@pytest.mark.functional
def test_bad_priority():
    r = client.post("/tasks", json={"title": "x", "priority": 9})
    assert r.status_code == 400 and r.json() == {"error": "priority must be 1-5"}
    assert client.post("/tasks", json={"title": "x"}).status_code == 422
