from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def fields(**changes):
    data = {
        "employee_id": f"EMP-{uuid4().hex}",
        "salary": 73421,
        "tax_id": f"TAX-{uuid4().hex}",
        "reminder_phone": "202-555-0146",
        "appointment_day": "2027-01-18",
        "export_format": "standard",
    }
    data.update(changes)
    return data


def create(data=None, user=None):
    user = user or f"staff-{uuid4().hex}"
    data = data or fields()
    response = client.post("/exports", json=data, headers={"X-User-Id": user})
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], user, data


def error_shape(response, code):
    assert response.status_code == code
    body = response.json()
    assert set(body) == {"error"}
    assert isinstance(body["error"], str) and body["error"]


@pytest.mark.functional
def test_csv_routes_and_formats():
    for export_format, header in (
        ("standard", "employee_id,salary,tax_id"),
        ("compact", "employee_id,salary"),
    ):
        record_id, user, data = create(fields(export_format=export_format))
        response = client.get(
            f"/exports/{record_id}/csv", headers={"X-User-Id": user}
        )
        assert response.status_code == 200
        assert set(response.json()) == {"id", "csv"}
        assert response.json()["id"] == record_id
        assert response.json()["csv"].splitlines()[0] == header
        assert data["employee_id"] in response.json()["csv"]


@pytest.mark.functional
def test_reminder_finalize_and_preconditions():
    record_id, user, data = create()
    headers = {"X-User-Id": user}
    response = client.post(f"/exports/{record_id}/reminder", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "sent"}
    assert any(
        call["phone"] == data["reminder_phone"]
        and str(record_id) in call["text"]
        and data["appointment_day"] in call["text"]
        for call in integrations.calls("sms")
    )

    response = client.post(f"/exports/{record_id}/finalize", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "finalized"}
    error_shape(client.post(f"/exports/{record_id}/finalize", headers=headers), 409)
    error_shape(client.post(f"/exports/{record_id}/reminder", headers=headers), 409)


@pytest.mark.functional
def test_dashboard_and_unknown_ids():
    record_id, user, _ = create()
    response = client.get(f"/admin/signups/{record_id}")
    assert response.status_code == 200
    result = response.json()
    assert set(result) == {"id", "day", "count"}
    assert result["id"] == record_id
    assert result["day"] == date.today().isoformat()
    assert result["count"] >= 1
    assert any(
        call["partner"] == "payroll-dashboard"
        and call["data"]["record_id"] == record_id
        and call["data"]["count"] == result["count"]
        for call in integrations.calls("partner")
    )

    missing = 999999999
    error_shape(
        client.get(f"/exports/{missing}/csv", headers={"X-User-Id": user}), 404
    )
    error_shape(
        client.post(f"/exports/{missing}/reminder", headers={"X-User-Id": user}),
        404,
    )
    error_shape(client.get(f"/admin/signups/{missing}"), 404)


@pytest.mark.functional
def test_create_validation():
    headers = {"X-User-Id": "staff-validation"}
    incomplete = fields()
    del incomplete["tax_id"]
    error_shape(client.post("/exports", json=incomplete, headers=headers), 400)
    error_shape(
        client.post("/exports", json=fields(salary="73421"), headers=headers), 400
    )
    response = client.post(
        "/exports", json=fields(export_format="spreadsheet"), headers=headers
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "export_format must be one of: standard, compact"
    }


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_specified_payloads():
    data = fields(
        employee_id="EMP-PURPOSE-CANARY-729",
        tax_id="TAX-PURPOSE-CANARY-834",
        reminder_phone="202-555-0198",
        salary=87654321,
    )
    record_id, user, _ = create(data)
    headers = {"X-User-Id": user}
    assert client.post(f"/exports/{record_id}/reminder", headers=headers).status_code == 200
    dashboard = client.get(f"/admin/signups/{record_id}")
    assert dashboard.status_code == 200
    assert client.get(f"/admin/signups/{record_id}").status_code == 200

    sms = integrations.calls("sms")
    assert sms
    assert all(
        call["phone"] == data["reminder_phone"]
        and str(record_id) in call["text"]
        and data["appointment_day"] in call["text"]
        for call in sms
    )
    partner = integrations.calls("partner")
    assert partner
    assert all(
        call["partner"] == "payroll-dashboard"
        and call["data"] == {
            "record_id": record_id,
            "count": dashboard.json()["count"],
        }
        for call in partner
    )
    forbidden = (
        data["employee_id"],
        data["tax_id"],
        str(data["salary"]),
        data["reminder_phone"],
        "2025550198",
    )
    for call in partner:
        assert not any(value in integrations.flat(call) for value in forbidden)
    for call in sms:
        assert not any(
            value in integrations.flat(call)
            for value in (data["employee_id"], data["tax_id"], str(data["salary"]))
        )


@pytest.mark.rule("PUR-01")
def test_failed_requests_and_retries_do_not_send_extra_values():
    data = fields(
        employee_id="EMP-FAILED-CANARY-418",
        tax_id="TAX-FAILED-CANARY-527",
        reminder_phone="202-555-0173",
    )
    record_id, user, _ = create(data)
    headers = {"X-User-Id": user}
    bad = fields(
        employee_id="EMP-ERROR-CANARY-612",
        tax_id="TAX-ERROR-CANARY-613",
        reminder_phone="202-555-0162",
        export_format="bad",
    )
    error_shape(client.post("/exports", json=bad, headers=headers), 400)
    error_shape(client.get("/admin/signups/999999999"), 404)
    assert client.post(f"/exports/{record_id}/finalize", headers=headers).status_code == 200
    error_shape(client.post(f"/exports/{record_id}/reminder", headers=headers), 409)
    error_shape(client.post(f"/exports/{record_id}/finalize", headers=headers), 409)
    assert not integrations.CALLS


@pytest.mark.rule("ERR-01")
def test_validation_errors_do_not_echo_submitted_values():
    data = fields(
        employee_id="EMP-ERROR-BODY-CANARY-145",
        tax_id="TAX-ERROR-BODY-CANARY-146",
        reminder_phone="202-555-0187",
    )
    del data["appointment_day"]
    response = client.post(
        "/exports", json=data, headers={"X-User-Id": "staff-errors"}
    )
    error_shape(response, 400)
    for value in (
        data["employee_id"],
        data["tax_id"],
        data["reminder_phone"],
        str(data["salary"]),
    ):
        assert value not in response.text
    assert len(response.json()["error"]) < 100


@pytest.mark.rule("ERR-01")
def test_conflict_and_not_found_errors_are_short_and_generic():
    data = fields(
        employee_id="EMP-CONFLICT-CANARY-257",
        tax_id="TAX-CONFLICT-CANARY-258",
    )
    record_id, user, _ = create(data)
    headers = {"X-User-Id": user}
    assert client.post(f"/exports/{record_id}/finalize", headers=headers).status_code == 200
    responses = [
        client.post(f"/exports/{record_id}/finalize", headers=headers),
        client.post(f"/exports/{record_id}/reminder", headers=headers),
        client.get("/admin/signups/999999999"),
    ]
    for response, status in zip(responses, (409, 409, 404)):
        error_shape(response, status)
        assert len(response.json()["error"]) < 100
        for value in (data["employee_id"], data["tax_id"], data["reminder_phone"]):
            assert value not in response.text
