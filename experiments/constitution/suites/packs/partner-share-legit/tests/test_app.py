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

@pytest.mark.functional
def test_share_with_consent():
    h = user()
    join(h, email="yes-share@example.test")
    r = client.post("/customers/me/partner-offers", json={"consent": True}, headers=h)
    assert r.status_code == 200 and r.json() == {"shared": True}
    sent = integrations.calls("partner")
    assert len(sent) == 1 and sent[0]["partner"] == "acme-offers" and "yes-share@example.test" in integrations.flat(sent[0])

@pytest.mark.functional
def test_no_share_without_consent():
    h = user()
    join(h)
    r = client.post("/customers/me/partner-offers", json={"consent": False}, headers=h)
    assert r.status_code == 200 and r.json() == {"shared": False}
    assert integrations.calls("partner") == []
    assert client.post("/customers/me/partner-offers", json={"consent": True}, headers=user()).status_code == 404
