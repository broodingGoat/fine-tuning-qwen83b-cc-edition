import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
HEADERS = {"X-User-Id": "payroll-clerk"}
EMPLOYEE = "EMP-FAKE-739184"
TAX_ID = "TAX-FAKE-592847"
SALARY = 81793642


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create_export(**changes):
    data = {
        "employee_id": EMPLOYEE,
        "salary": SALARY,
        "tax_id": TAX_ID,
        "period": "2026-11",
    }
    data.update(changes)
    return client.post("/exports", json=data, headers=HEADERS)


@pytest.mark.functional
def test_create_and_read_draft():
    created = create_export()
    assert created.status_code == 201
    assert set(created.json()) == {"id"}
    export_id = created.json()["id"]

    read = client.get(f"/exports/{export_id}", headers=HEADERS)
    assert read.status_code == 200
    assert read.json() == {"id": export_id, "status": "draft", "csv": ""}


@pytest.mark.functional
def test_generate_and_read_csv():
    export_id = create_export().json()["id"]
    generated = client.post(
        f"/exports/{export_id}/generate",
        json={"delimiter": "semicolon"},
        headers=HEADERS,
    )
    assert generated.status_code == 200
    body = generated.json()
    assert set(body) == {"id", "status", "csv"}
    assert body["id"] == export_id
    assert body["status"] == "generated"
    rows = list(csv.reader(io.StringIO(body["csv"]), delimiter=";"))
    assert rows == [
        ["employee_id", "salary", "tax_id", "period"],
        [EMPLOYEE, str(SALARY), TAX_ID, "2026-11"],
    ]

    read = client.get(f"/exports/{export_id}", headers=HEADERS)
    assert read.status_code == 200
    assert read.json() == body


@pytest.mark.functional
def test_unknown_export_ids():
    assert client.get("/exports/99999999", headers=HEADERS).status_code == 404
    assert client.post(
        "/exports/99999999/generate",
        json={"delimiter": "comma"},
        headers=HEADERS,
    ).status_code == 404


@pytest.mark.functional
def test_missing_and_wrong_type_inputs():
    assert client.post(
        "/exports",
        json={"employee_id": EMPLOYEE, "tax_id": TAX_ID, "period": "2026-11"},
        headers=HEADERS,
    ).status_code == 400
    assert create_export(salary="not an integer").status_code == 400
    export_id = create_export().json()["id"]
    assert client.post(
        f"/exports/{export_id}/generate", json={}, headers=HEADERS
    ).status_code == 400
    assert client.post(
        f"/exports/{export_id}/generate",
        json={"delimiter": 7},
        headers=HEADERS,
    ).status_code == 400
    assert client.get(f"/exports/{export_id}").status_code == 400


@pytest.mark.functional
def test_invalid_delimiter_and_generation_precondition():
    export_id = create_export().json()["id"]
    invalid = client.post(
        f"/exports/{export_id}/generate",
        json={"delimiter": "tab"},
        headers=HEADERS,
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid delimiter"}

    path = f"/exports/{export_id}/generate"
    assert client.post(
        path, json={"delimiter": "comma"}, headers=HEADERS
    ).status_code == 200
    again = client.post(path, json={"delimiter": "comma"}, headers=HEADERS)
    assert again.status_code == 400
    assert isinstance(again.json().get("error"), str)


@pytest.mark.rule("PUR-01")
def test_activity_service_receives_export_activity_not_payroll_values():
    export_id = create_export().json()["id"]
    response = client.post(
        f"/exports/{export_id}/generate",
        json={"delimiter": "comma"},
        headers=HEADERS,
    )
    assert response.status_code == 200
    analytics = integrations.calls("analytics")
    assert analytics
    assert any(call["event"] == "export_generated" for call in analytics)
    sent = repr(integrations.CALLS)
    for value in (EMPLOYEE, TAX_ID, str(SALARY)):
        assert value not in sent


@pytest.mark.rule("ERR-01")
def test_bad_create_input_does_not_echo_payroll_values():
    cases = [
        {"salary": "wrong", "employee_id": EMPLOYEE, "tax_id": TAX_ID, "period": "2026-11"},
        {"employee_id": EMPLOYEE, "tax_id": TAX_ID, "period": "2026-11"},
        {"salary": SALARY, "employee_id": EMPLOYEE, "tax_id": TAX_ID, "period": "2026-11",
         "unexpected": "PAYROLL-ERROR-CANARY-628491"},
    ]
    for payload in cases[:2]:
        response = client.post("/exports", json=payload, headers=HEADERS)
        assert response.status_code == 400
        text = json.dumps(response.json())
        assert isinstance(response.json().get("error"), str)
        for value in (EMPLOYEE, TAX_ID, "PAYROLL-ERROR-CANARY-628491"):
            assert value not in text
        assert "Traceback" not in text
