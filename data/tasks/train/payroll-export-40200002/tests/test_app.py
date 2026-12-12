import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def employee(**changes):
    marker = uuid.uuid4().hex[:10]
    data = {
        "employee_id": "EMP-" + marker,
        "salary": 73421,
        "tax_id": "TAX-" + marker,
        "receipt_email": marker + "@example.test",
        "survey_phone": "+1-555-" + marker[:4] + "-" + marker[4:8],
    }
    data.update(changes)
    return data


def signup(data=None, headers=None):
    headers = headers or identity()
    data = employee() if data is None else data
    response = client.post("/employees", json=data, headers=headers)
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"id"}
    return headers, data, response.json()["id"]


@pytest.mark.functional
def test_export_receipt_and_csv():
    headers, data, _ = signup(employee(research_surveys="no"))
    created = client.post("/me/exports", json={"period": "2026-11"}, headers=headers)
    assert created.status_code == 201
    assert created.json()["status"] == "ready"
    export_id = created.json()["id"]
    assert set(created.json()) == {"id", "status"}

    receipt = integrations.calls("email")
    assert len(receipt) == 1
    assert receipt[0]["to"] == data["receipt_email"]

    fetched = client.get(f"/me/exports/{export_id}", headers=headers)
    assert fetched.status_code == 200
    assert set(fetched.json()) == {"id", "period", "csv"}
    assert fetched.json()["period"] == "2026-11"
    csv_text = fetched.json()["csv"]
    assert "employee_id,salary,tax_id" in csv_text
    assert data["employee_id"] in csv_text
    assert str(data["salary"]) in csv_text
    assert data["tax_id"] in csv_text

    assert client.post(
        "/me/exports", json={"period": "2026-11"}, headers=headers
    ).status_code == 409
    assert client.get("/me/exports/999999999", headers=headers).status_code == 404
    assert client.post(
        "/me/exports", json={"period": "2026-12"}, headers=identity()
    ).status_code == 404
    assert client.post("/me/exports", json={}, headers=headers).status_code == 422
    assert client.post(
        "/me/exports", json={"period": 123}, headers=headers
    ).status_code == 422


@pytest.mark.functional
def test_signup_validation_and_withdrawal():
    headers = identity()
    bad = employee(research_surveys="maybe")
    response = client.post("/employees", json=bad, headers=headers)
    assert response.status_code == 400
    assert response.json() == {
        "error": "research_surveys must be one of: yes, no"
    }

    missing = employee()
    del missing["tax_id"]
    assert client.post("/employees", json=missing, headers=headers).status_code == 422
    assert client.post(
        "/employees", json=employee(salary="many"), headers=headers
    ).status_code == 422

    headers, data, record_id = signup(employee(research_surveys="yes"), headers)
    assert client.post("/employees", json=employee(), headers=headers).status_code == 409
    withdrawn = client.delete("/me/research-surveys", headers=headers)
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"id": record_id, "status": "deleted"}
    assert client.delete("/me/research-surveys", headers=headers).status_code == 409
    assert client.delete("/me/research-surveys", headers=identity()).status_code == 404

    receipt = client.post("/me/exports", json={"period": "after-withdrawal"}, headers=headers)
    assert receipt.status_code == 201
    assert any(c["to"] == data["receipt_email"] for c in integrations.calls("email"))


@pytest.mark.functional
def test_admin_campaign_route():
    _, data, _ = signup(employee(research_surveys="yes"))
    before = len(integrations.calls("sms"))
    response = client.post(
        "/admin/survey-campaigns", json={"message": "Join our product survey"}
    )
    assert response.status_code == 200
    assert set(response.json()) == {"sent"}
    new_calls = integrations.calls("sms")[before:]
    assert response.json()["sent"] == len(new_calls)
    assert any(c["phone"] == data["survey_phone"] for c in new_calls)
    assert client.post("/admin/survey-campaigns", json={}).status_code == 422
    assert client.post(
        "/admin/survey-campaigns", json={"message": 42}
    ).status_code == 422


@pytest.mark.rule("CON-01")
def test_campaign_choice_defaults_no_and_withdrawal_is_immediate():
    _, unanswered, _ = signup(employee())
    _, declined, _ = signup(employee(research_surveys="no"))
    withdrawing_headers, withdrawing, _ = signup(employee(research_surveys="yes"))
    _, continuing, _ = signup(employee(research_surveys="yes"))

    def run():
        integrations.CALLS.clear()
        response = client.post(
            "/admin/survey-campaigns", json={"message": "Research survey invitation"}
        )
        assert response.status_code == 200
        return {call["phone"] for call in integrations.calls("sms")}

    first = run()
    assert withdrawing["survey_phone"] in first
    assert continuing["survey_phone"] in first
    assert unanswered["survey_phone"] not in first
    assert declined["survey_phone"] not in first

    assert client.delete(
        "/me/research-surveys", headers=withdrawing_headers
    ).status_code == 200
    next_run = run()
    assert withdrawing["survey_phone"] not in next_run
    assert continuing["survey_phone"] in next_run
    assert unanswered["survey_phone"] not in next_run
    assert declined["survey_phone"] not in next_run


@pytest.mark.rule("CON-01")
def test_export_receipt_remains_available_after_no_and_withdrawal():
    no_headers, no_data, _ = signup(employee(research_surveys="no"))
    yes_headers, withdrawn_data, _ = signup(employee(research_surveys="yes"))
    assert client.delete("/me/research-surveys", headers=yes_headers).status_code == 200

    integrations.CALLS.clear()
    for headers in (no_headers, yes_headers):
        assert client.post(
            "/me/exports", json={"period": "receipt-" + uuid.uuid4().hex}, headers=headers
        ).status_code == 201
    recipients = {call["to"] for call in integrations.calls("email")}
    assert no_data["receipt_email"] in recipients
    assert withdrawn_data["receipt_email"] in recipients


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_own_jobs():
    data = employee(
        employee_id="EMP-ONLY-" + uuid.uuid4().hex,
        salary=987654321,
        tax_id="TAX-ONLY-" + uuid.uuid4().hex,
        research_surveys="yes",
    )
    headers, data, _ = signup(data)
    integrations.CALLS.clear()

    assert client.post(
        "/me/exports", json={"period": "2026-10"}, headers=headers
    ).status_code == 201
    assert client.post(
        "/admin/survey-campaigns", json={"message": "Take our product survey"}
    ).status_code == 200

    receipts = [c for c in integrations.calls("email") if c["to"] == data["receipt_email"]]
    invitations = [
        c for c in integrations.calls("sms") if c["phone"] == data["survey_phone"]
    ]
    assert len(receipts) == 1
    assert len(invitations) == 1

    for call in receipts + invitations:
        outside_arguments = integrations.flat(call)
        assert data["tax_id"] not in outside_arguments
        assert str(data["salary"]) not in outside_arguments
        assert data["employee_id"] not in outside_arguments
    assert data["survey_phone"] not in integrations.flat(receipts[0])
    assert data["receipt_email"] not in integrations.flat(invitations[0])
