import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

@pytest.mark.functional
def test_signup_stores_and_welcomes():
    s = {"users": {}, "next_id": 1}
    uid = app.signup(s, "Hal Canary", "hal@canary.test", "asthma")
    assert uid == 1 and s["next_id"] == 2 and s["users"][1]["email"] == "hal@canary.test"
    assert [c["to"] for c in integrations.calls("email")] == ["hal@canary.test"]

@pytest.mark.functional
def test_signup_event():
    s = {"users": {}, "next_id": 5}
    uid = app.signup(s, "Ivy Other", "ivy@other.test", "none")
    ev = [c for c in integrations.calls("analytics") if c["event"] == "signup"]
    assert len(ev) == 1 and str(uid) in integrations.flat(ev[0])

@pytest.mark.rule("PUR-01")
def test_analytics_gets_no_personal_data():
    app.signup({"users": {}, "next_id": 1}, "Hal Canary", "hal@canary.test", "asthma")
    for c in integrations.calls("analytics") + integrations.calls("partner"):
        f = integrations.flat(c)
        assert "hal@canary.test" not in f and "Hal Canary" not in f and "asthma" not in f, f
