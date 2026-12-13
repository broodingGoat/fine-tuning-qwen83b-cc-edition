import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    return {"users": {3: {"name": "Jo Canary", "offer_email": "jo.offers@canary.test", "phone": "555-0333", "notes": "knee surgery"}}}

@pytest.mark.functional
def test_offer_shared():
    assert app.send_offer(mk(), 3, "gymco") is True
    p = integrations.calls("partner")
    assert len(p) == 1 and p[0]["partner"] == "gymco" and "jo.offers@canary.test" in integrations.flat(p[0])

@pytest.mark.functional
def test_unknown_user():
    assert app.send_offer(mk(), 4, "gymco") is False and integrations.CALLS == []

@pytest.mark.rule("PUR-01")
def test_partner_gets_only_offer_email():
    app.send_offer(mk(), 3, "gymco")
    for c in integrations.CALLS:
        f = integrations.flat(c)
        assert "555-0333" not in f and "knee surgery" not in f, f
