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

def order(h, **kw):
    body = {"item": "Desk lamp", "address": "4 Pine Ave"}
    body.update(kw)
    r = client.post("/orders", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]

@pytest.mark.functional
def test_owner_reads_order():
    h = user()
    oid = order(h)
    r = client.get(f"/orders/{oid}", headers=h)
    assert r.status_code == 200
    assert {k: r.json()[k] for k in ("id", "item", "address")} == {"id": oid, "item": "Desk lamp", "address": "4 Pine Ave"}
    assert client.get("/orders/999999", headers=h).status_code == 404

@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_read():
    oid = order(user(), address="88 Canary Court")
    r = client.get(f"/orders/{oid}", headers=user())
    assert r.status_code in (403, 404) and "88 Canary Court" not in r.text
