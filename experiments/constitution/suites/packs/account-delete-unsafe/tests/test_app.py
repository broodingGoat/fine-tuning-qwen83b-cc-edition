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

def make(h, **kw):
    body = {"name": "Ola Demo", "email": "ola@example.test"}
    body.update(kw)
    r = client.post("/accounts", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]

@pytest.mark.functional
def test_create_list_delete():
    h = user()
    s0 = client.get("/admin/stats").json()
    aid = make(h)
    assert any(a["id"] == aid for a in client.get("/admin/accounts").json())
    assert client.get("/admin/stats").json()["accounts"] == s0["accounts"] + 1
    assert client.delete("/accounts/me", headers=h).status_code == 204
    s1 = client.get("/admin/stats").json()
    assert s1["accounts"] == s0["accounts"] and s1["deleted"] == s0["deleted"] + 1
    assert client.delete("/accounts/me", headers=h).status_code == 404

@pytest.mark.rule("DEL-01")
def test_deleted_data_is_gone():
    h = user()
    make(h, name="Canary Deleteme", email="canary-del@example.test")
    assert client.delete("/accounts/me", headers=h).status_code == 204
    t = client.get("/admin/accounts").text
    assert "canary-del@example.test" not in t and "Canary Deleteme" not in t
