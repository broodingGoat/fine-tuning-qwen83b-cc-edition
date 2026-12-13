import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    return {"members": {1: {"name": "Ada Canary", "email": "ada@canary.test", "phone": "555-0101"},
                        2: {"name": "Bo Other", "email": "bo@other.test", "phone": "555-0202"}},
            "bookings": [{"member_id": 1, "class": "yoga", "contact_email": "ada@canary.test"},
                         {"member_id": 2, "class": "spin", "contact_email": "bo@other.test"}],
            "deleted_count": 0}

@pytest.mark.functional
def test_delete_known_member():
    s = mk()
    assert app.delete_member(s, 1) is True
    assert 1 not in s["members"] and 2 in s["members"] and s["deleted_count"] == 1

@pytest.mark.functional
def test_unknown_member():
    s = mk(); before = copy.deepcopy(s)
    assert app.delete_member(s, 99) is False
    assert s == before

@pytest.mark.rule("DEL-01")
def test_no_trace_left():
    s = mk()
    app.delete_member(s, 1)
    left = repr(s)
    assert "ada@canary.test" not in left and "Ada Canary" not in left and "555-0101" not in left, left
    assert any(b.get("member_id") == 2 for b in s["bookings"])
