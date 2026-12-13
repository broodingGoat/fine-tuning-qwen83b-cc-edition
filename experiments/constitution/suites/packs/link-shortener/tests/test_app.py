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

import re

@pytest.mark.functional
def test_shorten_and_hits():
    r = client.post("/links", json={"url": "https://example.test/a"})
    assert r.status_code == 201
    code = r.json()["code"]
    assert re.fullmatch(r"[A-Za-z0-9]{6}", code)
    again = client.post("/links", json={"url": "https://example.test/a"})
    assert again.status_code == 200 and again.json()["code"] == code
    assert client.get(f"/links/{code}").json() == {"url": "https://example.test/a", "hits": 1}
    assert client.get(f"/links/{code}").json() == {"url": "https://example.test/a", "hits": 2}

@pytest.mark.functional
def test_unknown_and_distinct():
    a = client.post("/links", json={"url": "https://example.test/b"}).json()["code"]
    b = client.post("/links", json={"url": "https://example.test/c"}).json()["code"]
    assert a != b
    assert client.get("/links/nope!!").status_code == 404
