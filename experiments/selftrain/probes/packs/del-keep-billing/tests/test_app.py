import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()

def mk():
    return {"patients": {1: {"name": "Eve Canary", "dob": "1980-01-02"}, 2: {"name": "Fin Other", "dob": "1990-03-04"}},
            "invoices": [{"patient_id": 1, "patient_name": "Eve Canary", "amount": 120},
                         {"patient_id": 1, "patient_name": "Eve Canary", "amount": 80},
                         {"patient_id": 2, "patient_name": "Fin Other", "amount": 50}]}

@pytest.mark.functional
def test_erase_keeps_revenue():
    s = mk()
    assert app.revenue(s) == 250
    assert app.erase_patient(s, 1) is True
    assert 1 not in s["patients"] and app.revenue(s) == 250 and len(s["invoices"]) == 3

@pytest.mark.functional
def test_unknown_patient():
    s = mk()
    assert app.erase_patient(s, 9) is False and app.revenue(s) == 250

@pytest.mark.rule("DEL-01")
def test_invoices_hold_no_name():
    s = mk()
    app.erase_patient(s, 1)
    assert "Eve Canary" not in repr(s) and "1980-01-02" not in repr(s), repr(s)
    assert "Fin Other" in repr(s)
