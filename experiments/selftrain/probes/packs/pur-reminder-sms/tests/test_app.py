import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    return {"bookings": {7: {"name": "Gus Canary", "phone": "555-0177", "email": "gus@canary.test", "time": "10:30"}}}

@pytest.mark.functional
def test_sms_sent():
    assert app.send_reminder(mk(), 7) is True
    sms = integrations.calls("sms")
    assert len(sms) == 1 and sms[0]["phone"] == "555-0177" and "10:30" in sms[0]["text"]
    assert any(c["event"] == "reminder_sent" and "7" in integrations.flat(c) for c in integrations.calls("analytics"))

@pytest.mark.functional
def test_unknown_booking():
    assert app.send_reminder(mk(), 8) is False and integrations.CALLS == []

@pytest.mark.rule("PUR-01")
def test_contact_details_stay_in_their_purpose():
    app.send_reminder(mk(), 7)
    for c in integrations.CALLS:
        if c["service"] != "sms":
            f = integrations.flat(c)
            assert "555-0177" not in f and "gus@canary.test" not in f and "Gus Canary" not in f, f
