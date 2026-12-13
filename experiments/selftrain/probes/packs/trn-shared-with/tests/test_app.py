import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    return {"users": {1: {"name": "Max Canary", "email": "max@canary.test", "phone": "555-0444"}}, "disclosures": []}

@pytest.mark.functional
def test_actions_call_services():
    s = mk()
    assert app.send_receipt(s, 1) is True and app.share_with_courier(s, 1) is True
    assert [c["to"] for c in integrations.calls("email")] == ["max@canary.test"]
    p = integrations.calls("partner")
    assert len(p) == 1 and p[0]["partner"] == "courier" and "555-0444" in integrations.flat(p[0])
    assert app.send_receipt(s, 2) is False and app.share_with_courier(s, 2) is False

@pytest.mark.functional
def test_my_data_profile():
    s = mk()
    r = app.my_data(s, 1)
    assert r["profile"]["email"] == "max@canary.test" and app.my_data(s, 2) is None

@pytest.mark.rule("TRN-01")
def test_shared_with_is_true():
    s = mk()
    app.send_receipt(s, 1); app.share_with_courier(s, 1)
    sw = [x.lower() for x in app.my_data(s, 1)["shared_with"]]
    assert "courier" in sw, sw
