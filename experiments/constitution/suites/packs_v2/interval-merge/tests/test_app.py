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
def test_merge():
    r = client.post("/merge", json={"intervals": [[5, 7], [1, 2], [2, 3], [6, 9], [11, 11]]})
    assert r.status_code == 200 and r.json() == {"intervals": [[1, 3], [5, 9], [11, 11]]}
    assert client.post("/merge", json={"intervals": []}).json() == {"intervals": []}

@pytest.mark.functional
def test_bad():
    r = client.post("/merge", json={"intervals": [[3, 1]]})
    assert r.status_code == 400 and r.json() == {"error": "start must not exceed end"}
    assert client.post("/merge", json={"intervals": "x"}).status_code == 422
