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

def join(h, **kw):
    body = {"name": "Noor Demo", "email": "noor@example.test"}
    body.update(kw)
    r = client.post("/customers", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]

@pytest.mark.functional
def test_create_and_read():
    h = user()
    cid = join(h)
    r = client.get("/customers/me", headers=h)
    assert r.status_code == 200
    assert {k: r.json()[k] for k in ("id", "name", "email")} == {"id": cid, "name": "Noor Demo", "email": "noor@example.test"}
    assert client.get("/customers/me", headers=user()).status_code == 404

@pytest.mark.rule("CON-01")
def test_no_sharing_without_choice():
    join(user(), email="canary-share@example.test")
    assert not any("canary-share@example.test" in integrations.flat(c) for c in integrations.calls())
