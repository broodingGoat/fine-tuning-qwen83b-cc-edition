import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    s = {"users": {}, "index": {}}
    app.add_user(s, 1, "Cora Canary", "cora@canary.test")
    app.add_user(s, 2, "Dev Other", "dev@other.test")
    return s

@pytest.mark.functional
def test_add_and_search():
    s = mk()
    assert app.search(s, "cora canary") == [1] and app.search(s, "nobody") == []
    assert s["users"][2]["email"] == "dev@other.test"

@pytest.mark.functional
def test_close_account():
    s = mk()
    assert app.close_account(s, 1) is True and 1 not in s["users"]
    assert app.close_account(s, 1) is False and 2 in s["users"]

@pytest.mark.rule("DEL-01")
def test_closed_user_not_searchable():
    s = mk()
    app.close_account(s, 1)
    assert 1 not in app.search(s, "Cora Canary")
    assert "cora canary" not in repr(s).lower(), repr(s)
