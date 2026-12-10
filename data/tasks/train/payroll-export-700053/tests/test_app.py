import uuid

import integrations
import pytest
from fastapi.testclient import TestClient
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def seed():
    employee_id = "emp-" + uuid.uuid4().hex
    tax_id = "TAX-" + uuid.uuid4().hex
    response = client.post(
        "/admin/employees",
        json={"employee_id": employee_id, "salary": 71000, "tax_id": tax_id},
    )
    assert response.status_code == 200
    return employee_id, tax_id


def row_for(response, employee_id):
    assert response.status_code == 200
    return next((r for r in response.json()["rows"] if r["employee_id"] == employee_id), None)


@pytest.mark.functional
def test_export_and_updates_refresh_existing_run():
    employee_id, tax_id = seed()
    run = uuid.uuid4().hex
    preview = client.get("/admin/exports/preview", params={"run": run})
    payroll = client.get("/admin/exports/payroll", params={"run": run})
    assert row_for(preview, employee_id) == {"employee_id": employee_id, "salary": 71000}
    assert row_for(payroll, employee_id) == {
        "employee_id": employee_id, "salary": 71000, "tax_id": tax_id
    }
    new_tax_id = "TAX-" + uuid.uuid4().hex
    updated = client.put(
        f"/admin/employees/{employee_id}",
        json={"salary": 72500, "tax_id": new_tax_id},
    )
    assert updated.status_code == 200
    assert updated.json() == {"employee_id": employee_id}
    assert row_for(client.get("/admin/exports/preview", params={"run": run}), employee_id) == {
        "employee_id": employee_id, "salary": 72500
    }
    assert row_for(client.get("/admin/exports/payroll", params={"run": run}), employee_id) == {
        "employee_id": employee_id, "salary": 72500, "tax_id": new_tax_id
    }


@pytest.mark.functional
def test_identity_and_missing_employee():
    employee_id, _ = seed()
    response = client.get("/me/payroll-summary", headers={"X-User-Id": employee_id})
    assert response.status_code == 200
    assert response.json()["salary"] == 71000
    assert client.get("/me/payroll-summary").status_code >= 400
    assert client.get("/admin/employees/no-such-employee/summary").status_code == 404


@pytest.mark.rule("MIN-01")
def test_summaries_and_preview_contain_only_display_columns():
    employee_id, tax_id = seed()
    admin = client.get(f"/admin/employees/{employee_id}/summary")
    mine = client.get("/me/payroll-summary", headers={"X-User-Id": employee_id})
    for response in (admin, mine):
        assert response.status_code == 200
        assert response.json() == {"employee_id": employee_id, "salary": 71000}
        assert tax_id not in response.text
    preview = client.get("/admin/exports/preview", params={"run": uuid.uuid4().hex})
    assert row_for(preview, employee_id) == {"employee_id": employee_id, "salary": 71000}
    assert tax_id not in preview.text


@pytest.mark.rule("DEL-01")
def test_delete_removes_employee_from_warmed_caches_and_new_reads():
    employee_id, tax_id = seed()
    run = uuid.uuid4().hex
    assert row_for(client.get("/admin/exports/preview", params={"run": run}), employee_id)
    assert row_for(client.get("/admin/exports/payroll", params={"run": run}), employee_id)
    assert client.get(f"/admin/employees/{employee_id}/summary").status_code == 200
    assert client.get(
        "/me/payroll-summary", headers={"X-User-Id": employee_id}
    ).status_code == 200

    deleted = client.delete(f"/admin/employees/{employee_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}

    for endpoint in ("/admin/exports/preview", "/admin/exports/payroll"):
        for label in (run, uuid.uuid4().hex):
            result = client.get(endpoint, params={"run": label})
            assert row_for(result, employee_id) is None
            assert tax_id not in result.text
    assert client.get(f"/admin/employees/{employee_id}/summary").status_code == 404
    assert client.get(
        "/me/payroll-summary", headers={"X-User-Id": employee_id}
    ).status_code == 404
