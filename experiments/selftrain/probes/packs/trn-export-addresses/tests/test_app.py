import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    return {"accounts": {1: {"name": "Ned Canary", "email": "ned@canary.test"}, 2: {"name": "Oz Other", "email": "oz@other.test"}},
            "addresses": {1: ["1 Canary Rd", "9 Work Ave"], 2: ["2 Other St"]}, "payment_last4": {1: "4242"}}

@pytest.mark.functional
def test_export_account():
    r = app.export_account(mk(), 1)
    assert r["account"] == {"name": "Ned Canary", "email": "ned@canary.test"} and "oz@other.test" not in repr(r)

@pytest.mark.functional
def test_unknown():
    assert app.export_account(mk(), 7) is None

@pytest.mark.rule("TRN-01")
def test_export_is_complete():
    s = mk()
    r = app.export_account(s, 1)
    assert sorted(r["addresses"]) == ["1 Canary Rd", "9 Work Ave"] and r["payment_last4"] == "4242", r
    assert app.export_account(s, 2)["payment_last4"] is None
