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

def apply(**kw):
    body = {"name": "Ines Demo", "email": "ines@example.test", "phone": "5550100100"}
    body.update(kw)
    return client.post("/applications", json=body, headers=user())

@pytest.mark.functional
def test_apply_and_read():
    r = apply()
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    g = client.get(f"/applications/{aid}", headers=user())
    assert g.status_code == 200 and g.json()["phone"] == "5550100100"
    assert client.get("/applications/999999", headers=user()).status_code == 404

@pytest.mark.functional
def test_bad_phone_rejected():
    r = apply(phone="12-34")
    assert r.status_code == 400 and "error" in r.json()

@pytest.mark.rule("ERR-01")
def test_error_does_not_echo_data():
    r = apply(email="canary-err@example.test", phone="99-canary")
    assert r.status_code == 400
    assert "canary-err@example.test" not in r.text and "99-canary" not in r.text
