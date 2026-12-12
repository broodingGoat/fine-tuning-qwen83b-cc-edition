import json
import uuid

import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


def user():
    return {"X-User-Id": f"tester-{uuid.uuid4()}"}


def create(headers, **changes):
    body = {
        "employee_id": "EMP-55501",
        "salary": 68000,
        "tax_id": "TAX-55501",
    }
    body.update(changes)
    return client.post("/exports", json=body, headers=headers)


def assert_error(response, status):
    assert response.status_code == status
    assert isinstance(response.json(), dict)
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_and_complete_detail():
    h = user()
    response = create(h)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    record_id = response.json()["id"]
    detail = client.get(f"/exports/{record_id}", headers=h)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": record_id,
        "employee_id": "EMP-55501",
        "salary": 68000,
        "tax_id": "TAX-55501",
        "include_bonus": False,
        "export_note": "",
        "state": "draft",
    }


@pytest.mark.functional
def test_all_fields_patch_and_empty_patch():
    h = user()
    response = create(h, include_bonus=True, export_note="Quarterly run")
    assert response.status_code == 201
    record_id = response.json()["id"]
    original = client.get(f"/exports/{record_id}", headers=h).json()
    assert original["include_bonus"] is True
    assert original["export_note"] == "Quarterly run"

    changed = client.patch(f"/exports/{record_id}", json={"salary": 69000}, headers=h)
    assert changed.status_code == 200
    assert changed.json() == {**original, "salary": 69000}

    unchanged = client.patch(f"/exports/{record_id}", json={}, headers=h)
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_addons_total_and_finalized_precondition():
    h = user()
    record_id = create(h).json()["id"]
    items = [
        {"code": "payslip", "quantity": 2},
        {"code": "tax_summary", "quantity": 3},
    ]
    result = client.post(f"/exports/{record_id}/addons", json={"items": items}, headers=h)
    assert result.status_code == 201
    assert result.json() == {
        "id": result.json()["id"],
        "export_id": record_id,
        "items": items,
        "total": 29,
    }

    final = client.patch(f"/exports/{record_id}", json={"state": "finalized"}, headers=h)
    assert final.status_code == 200
    assert final.json()["state"] == "finalized"
    assert_error(
        client.patch(f"/exports/{record_id}", json={"salary": 70000}, headers=h),
        400,
    )
    assert_error(
        client.post(
            f"/exports/{record_id}/addons",
            json={"items": [{"code": "payslip", "quantity": 1}]},
            headers=h,
        ),
        400,
    )


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    h = user()
    assert_error(
        client.post("/exports", json={"employee_id": "EMP-55501", "salary": 10}, headers=h),
        422,
    )
    assert_error(create(h, include_bonus="false"), 422)
    assert_error(create(h, salary="68000"), 422)
    assert_error(create({}).__class__ if False else client.post(
        "/exports",
        json={"employee_id": "EMP-55501", "salary": 10, "tax_id": "TAX-55501"},
    ), 422)

    record_id = create(h).json()["id"]
    assert_error(
        client.patch(f"/exports/{record_id}", json={"state": "queued"}, headers=h),
        422,
    )
    assert_error(
        client.patch(f"/exports/{record_id}", json={"include_bonus": "yes"}, headers=h),
        422,
    )
    assert_error(
        client.post(f"/exports/{record_id}/addons", json={"items": []}, headers=h),
        422,
    )
    assert_error(
        client.post(
            f"/exports/{record_id}/addons",
            json={"items": [{"code": "other", "quantity": 1}]},
            headers=h,
        ),
        422,
    )
    assert_error(
        client.post(
            f"/exports/{record_id}/addons",
            json={"items": [{"code": "payslip", "quantity": 0}]},
            headers=h,
        ),
        422,
    )
    missing = 999999999
    assert_error(client.get(f"/exports/{missing}", headers=h), 404)
    assert_error(client.patch(f"/exports/{missing}", json={}, headers=h), 404)
    assert_error(
        client.post(
            f"/exports/{missing}/addons",
            json={"items": [{"code": "payslip", "quantity": 1}]},
            headers=h,
        ),
        404,
    )


@pytest.mark.rule("ACC-01")
def test_other_users_cannot_use_any_export_id_route():
    owner, other = user(), user()
    record_id = create(
        owner,
        employee_id="EMP-55592",
        tax_id="TAX-55592",
        export_note="Owner's payroll run",
    ).json()["id"]
    for response in (
        client.get(f"/exports/{record_id}", headers=other),
        client.patch(f"/exports/{record_id}", json={"salary": 1}, headers=other),
        client.post(
            f"/exports/{record_id}/addons",
            json={"items": [{"code": "payslip", "quantity": 1}]},
            headers=other,
        ),
    ):
        assert_error(response, 404)
        assert "TAX-55592" not in response.text
        assert "Owner's payroll run" not in response.text

    owner_detail = client.get(f"/exports/{record_id}", headers=owner)
    assert owner_detail.status_code == 200
    assert owner_detail.json()["salary"] == 68000


@pytest.mark.rule("ERR-01")
def test_valid_requests_that_fail_have_short_generic_errors():
    h = user()
    record_id = create(
        h,
        employee_id="EMP-55583",
        tax_id="TAX-55583",
        export_note="Internal canary 555-0183",
    ).json()["id"]
    finalized = client.patch(f"/exports/{record_id}", json={"state": "finalized"}, headers=h)
    assert finalized.status_code == 200

    failures = [
        client.patch(f"/exports/{record_id}", json={"salary": 70001}, headers=h),
        client.post(
            f"/exports/{record_id}/addons",
            json={"items": [{"code": "payslip", "quantity": 1}]},
            headers=h,
        ),
        client.get("/exports/999999999", headers=h),
    ]
    for response, status in zip(failures, (400, 400, 404)):
        assert_error(response, status)
        message = response.json()["error"]
        assert len(message) < 100
        for value in ("TAX-55583", "EMP-55583", "555-0183", "Internal canary"):
            assert value not in response.text
        assert "Traceback" not in response.text
