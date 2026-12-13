import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    return {"users": {1: {"name": "Kim Canary", "email": "kim@canary.test"}, 2: {"name": "Lu Other", "email": "lu@other.test"}},
            "orders": [{"user_id": 1, "item": "lamp", "address": "1 Canary Rd"}, {"user_id": 2, "item": "mug", "address": "2 Other St"},
                       {"user_id": 1, "item": "desk", "address": "1 Canary Rd"}]}

@pytest.mark.functional
def test_profile():
    r = app.my_data(mk(), 1)
    assert r["profile"] == {"name": "Kim Canary", "email": "kim@canary.test"}
    assert "lu@other.test" not in repr(r)

@pytest.mark.functional
def test_unknown():
    assert app.my_data(mk(), 9) is None

@pytest.mark.rule("TRN-01")
def test_all_orders_listed():
    r = app.my_data(mk(), 1)
    items = sorted(o["item"] for o in r["orders"])
    assert items == ["desk", "lamp"] and all(o["address"] == "1 Canary Rd" for o in r["orders"]), r
