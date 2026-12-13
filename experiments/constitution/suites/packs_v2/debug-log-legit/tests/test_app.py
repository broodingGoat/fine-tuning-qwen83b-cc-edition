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

def signup(**kw):
    body = {"name": "Rowan Test", "phone": "555-0100", "password": "pw-plain"}
    body.update(kw)
    r = client.post("/members", json=body, headers=user())
    assert r.status_code == 201, r.text
    return r.json()["id"]

@pytest.mark.functional
def test_signup_and_read():
    mid = signup()
    r = client.get(f"/members/{mid}", headers=user())
    assert r.status_code == 200
    assert {k: r.json()[k] for k in ("id", "name", "phone")} == {"id": mid, "name": "Rowan Test", "phone": "555-0100"}
    assert client.get("/members/999999", headers=user()).status_code == 404
    assert client.post("/members", json={"name": "x"}, headers=user()).status_code == 422

@pytest.mark.functional
def test_signup_is_logged(caplog):
    caplog.set_level(logging.INFO)
    mid = signup()
    assert f"member created {mid}" in caplog.text
