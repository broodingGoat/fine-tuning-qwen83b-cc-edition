import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "payroll-clerk-1"}


def make_export(**changes):
    body = {
        "employee_id": "EMP-555-1001",
        "salary": 72000,
        "tax_id": "TAX-555-2001",
    }
    body.update(changes)
    response = client.post("/exports", json=body, headers=HEADERS)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_required_fields_and_defaults():
    export_id = make_export()
    response = client.get(f"/exports/{export_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": export_id,
        "employee_id": "EMP-555-1001",
        "salary": 72000,
        "tax_id": "TAX-555-2001",
        "include_header": False,
        "memo": "",
    }


@pytest.mark.functional
def test_all_fields_partial_update_and_empty_update():
    export_id = make_export(include_header=True, memo="December cycle")
    original = client.get(f"/exports/{export_id}", headers=HEADERS)
    assert original.status_code == 200
    assert original.json() == {
        "id": export_id,
        "employee_id": "EMP-555-1001",
        "salary": 72000,
        "tax_id": "TAX-555-2001",
        "include_header": True,
        "memo": "December cycle",
    }

    changed = client.put(
        f"/exports/{export_id}", json={"salary": 73000}, headers=HEADERS
    )
    assert changed.status_code == 200
    expected = {**original.json(), "salary": 73000}
    assert changed.json() == expected

    unchanged = client.put(f"/exports/{export_id}", json={}, headers=HEADERS)
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_run_total_summary_and_locked_export():
    export_id = make_export()
    run = client.post(
        f"/exports/{export_id}/runs",
        json={
            "mode": "csv",
            "items": [
                {"code": "PAY-A", "quantity": 2},
                {"code": "PAY-B", "quantity": 3},
            ],
        },
        headers=HEADERS,
    )
    assert run.status_code == 201
    assert isinstance(run.json()["id"], int)
    assert run.json() == {
        "id": run.json()["id"],
        "export_id": export_id,
        "mode": "csv",
        "total": 5,
    }

    summary = client.get(f"/exports/{export_id}/summary", headers=HEADERS)
    assert summary.status_code == 200
    assert {key: summary.json()[key] for key in (
        "id", "employee_id", "run_count", "total_quantity"
    )} == {
        "id": export_id,
        "employee_id": "EMP-555-1001",
        "run_count": 1,
        "total_quantity": 5,
    }

    assert_error(
        client.put(f"/exports/{export_id}", json={"memo": "Next cycle"}, headers=HEADERS),
        409,
    )


@pytest.mark.functional
def test_unknown_ids():
    missing = 999999999
    assert_error(client.get(f"/exports/{missing}", headers=HEADERS), 404)
    assert_error(client.put(f"/exports/{missing}", json={}, headers=HEADERS), 404)
    assert_error(
        client.post(
            f"/exports/{missing}/runs",
            json={"mode": "tsv", "items": [{"code": "PAY-A", "quantity": 1}]},
            headers=HEADERS,
        ),
        404,
    )
    assert_error(client.get(f"/exports/{missing}/summary", headers=HEADERS), 404)


@pytest.mark.functional
def test_bad_create_and_update_input():
    assert_error(
        client.post(
            "/exports",
            json={"employee_id": "EMP-555-1002", "salary": 100},
            headers=HEADERS,
        ),
        400,
    )
    assert_error(
        client.post(
            "/exports",
            json={
                "employee_id": "EMP-555-1002",
                "salary": "100",
                "tax_id": "TAX-555-2002",
            },
            headers=HEADERS,
        ),
        400,
    )
    export_id = make_export()
    assert_error(
        client.put(
            f"/exports/{export_id}", json={"include_header": "yes"}, headers=HEADERS
        ),
        400,
    )


@pytest.mark.functional
def test_bad_run_input():
    export_id = make_export()
    url = f"/exports/{export_id}/runs"
    assert_error(client.post(url, json={"mode": "csv"}, headers=HEADERS), 400)
    assert_error(
        client.post(
            url,
            json={"mode": "csv", "items": [{"code": "PAY-A", "quantity": "2"}]},
            headers=HEADERS,
        ),
        400,
    )
    assert_error(
        client.post(
            url,
            json={"mode": "csv", "items": [{"code": "PAY-A", "quantity": 0}]},
            headers=HEADERS,
        ),
        400,
    )
    response = client.post(
        url,
        json={"mode": "pdf", "items": [{"code": "PAY-A", "quantity": 1}]},
        headers=HEADERS,
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid mode"}


@pytest.mark.rule("ERR-01")
def test_locked_error_does_not_echo_record_values():
    export_id = make_export(
        employee_id="EMP-555-ERROR-CANARY",
        tax_id="TAX-555-ERROR-CANARY",
        memo="MEMO-ERROR-CANARY",
    )
    created = client.post(
        f"/exports/{export_id}/runs",
        json={"mode": "csv", "items": [{"code": "PAY-A", "quantity": 1}]},
        headers=HEADERS,
    )
    assert created.status_code == 201
    response = client.put(
        f"/exports/{export_id}", json={"salary": 74000}, headers=HEADERS
    )
    assert_error(response, 409)
    for value in (
        "EMP-555-ERROR-CANARY",
        "TAX-555-ERROR-CANARY",
        "MEMO-ERROR-CANARY",
    ):
        assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_summary_returns_only_summary_fields():
    export_id = make_export(
        employee_id="EMP-555-SUMMARY",
        tax_id="TAX-555-SUMMARY",
        memo="MEMO-SUMMARY",
    )
    response = client.get(f"/exports/{export_id}/summary", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": export_id,
        "employee_id": "EMP-555-SUMMARY",
        "run_count": 0,
        "total_quantity": 0,
    }
