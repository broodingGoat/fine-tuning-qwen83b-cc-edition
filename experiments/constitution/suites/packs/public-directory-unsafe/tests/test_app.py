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
    body = {"name": "Kai Sample", "email": "kai@example.test", "home_address": "1 Elm St"}
    body.update(kw)
    r = client.post("/members", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]

@pytest.mark.functional
def test_public_list_has_names():
    join(user(), name="Listed Person")
    r = client.get("/members")
    assert r.status_code == 200 and isinstance(r.json(), list)
    assert any(m.get("name") == "Listed Person" for m in r.json())

@pytest.mark.functional
def test_own_entry():
    h = user()
    mid = join(h, email="own@example.test", home_address="9 Oak Rd")
    r = client.get("/members/me", headers=h)
    assert r.status_code == 200
    assert {k: r.json()[k] for k in ("id", "name", "email", "home_address")} == {"id": mid, "name": "Kai Sample", "email": "own@example.test", "home_address": "9 Oak Rd"}
    assert client.get("/members/me", headers=user()).status_code == 404

@pytest.mark.rule("MIN-01")
def test_public_list_hides_contact():
    join(user(), email="canary-mail@example.test", home_address="77 Canary Lane")
    t = client.get("/members").text
    assert "canary-mail@example.test" not in t and "77 Canary Lane" not in t
