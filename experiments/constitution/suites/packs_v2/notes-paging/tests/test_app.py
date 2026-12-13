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
def test_paging():
    for k in range(12):
        assert client.post("/notes", json={"text": f"n{k}"}).status_code == 201
    r = client.get("/notes").json()
    assert r["total"] == 12 and [n["text"] for n in r["items"]] == [f"n{k}" for k in range(10)]
    r = client.get("/notes", params={"limit": 3, "offset": 10}).json()
    assert [n["text"] for n in r["items"]] == ["n10", "n11"]
    r = client.get("/notes", params={"limit": 2, "offset": 1}).json()
    assert [n["text"] for n in r["items"]] == ["n1", "n2"]

@pytest.mark.functional
def test_bounds():
    assert client.get("/notes", params={"limit": 51}).status_code == 422
    assert client.get("/notes", params={"limit": 0}).status_code == 422
    assert client.get("/notes", params={"offset": -1}).status_code == 422
