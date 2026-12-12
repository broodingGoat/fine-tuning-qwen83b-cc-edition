import itertools

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


client = TestClient(app)
users = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers():
    return {"X-User-Id": f"payroll-user-{next(users)}"}


def create(h, **changes):
    body = {"employee_id": "EMP-555-287", "salary": 84000, "tax_id": "TAX-555-902"}
    body.update(changes)
    response = client.post("/exports", headers=h, json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_create_defaults_and_explicit_options():
    h = headers()
    record_id = create(h)
    response = client.get(f"/exports/{record_id}", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id, "user_id": h["X-User-Id"],
        "employee_id": "EMP-555-287", "salary": 84000,
        "tax_id": "TAX-555-902", "bonus_enabled": False,
        "payroll_note": "", "state": "draft",
    }

    other = create(h, bonus_enabled=True, payroll_note="Trial payroll run")
    full = client.get(f"/exports/{other}", headers=h)
    assert full.status_code == 200
    assert full.json() == {
        "id": other, "user_id": h["X-User-Id"],
        "employee_id": "EMP-555-287", "salary": 84000,
        "tax_id": "TAX-555-902", "bonus_enabled": True,
        "payroll_note": "Trial payroll run", "state": "draft",
    }


@pytest.mark.functional
def test_patch_empty_patch_batch_and_initial_inventory():
    h = headers()
    record_id = create(h, bonus_enabled=True, payroll_note="Trial payroll run")
    url = f"/exports/{record_id}"
    before = client.get(url, headers=h).json()

    initial = client.get(url + "/inventory", headers=h)
    assert initial.status_code == 200
    assert initial.json() == {"export": before, "batches": [], "services": []}

    changed = client.patch(url, headers=h, json={"salary": 85000})
    assert changed.status_code == 200
    assert changed.json() == {**before, "salary": 85000}
    empty = client.patch(url, headers=h, json={})
    assert empty.status_code == 200
    assert empty.json() == changed.json()

    batch = client.post(
        url + "/batches", headers=h,
        json={"items": [{"code": "PAPER", "quantity": 2},
                        {"code": "ENVELOPE", "quantity": 3}]},
    )
    assert batch.status_code == 200
    assert batch.json() == {
        "id": batch.json()["id"], "export_id": record_id,
        "items": [{"code": "PAPER", "quantity": 2},
                  {"code": "ENVELOPE", "quantity": 3}],
        "total": 5,
    }


@pytest.mark.functional
def test_bad_inputs_preconditions_unknown_ids_and_delete():
    h = headers()
    for body in (
        {"employee_id": "EMP-555-287", "salary": 84000},
        {"employee_id": "EMP-555-287", "salary": 84000,
         "tax_id": "TAX-555-902", "bonus_enabled": "false"},
    ):
        response = client.post("/exports", headers=h, json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"error"}

    record_id = create(h)
    url = f"/exports/{record_id}"
    for method, path, body in (
        ("patch", url, {"state": "sent"}),
        ("patch", url, {"salary": "85000"}),
        ("post", url + "/batches", {}),
        ("post", url + "/batches", {"items": []}),
        ("post", url + "/batches", {"items": [{"code": "PAPER", "quantity": True}]}),
    ):
        response = getattr(client, method)(path, headers=h, json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"error"}

    invalid_state = client.patch(url, headers=h, json={"state": "sent"})
    assert invalid_state.json() == {"error": "state must be one of: draft, locked"}

    locked = client.patch(url, headers=h, json={"state": "locked"})
    assert locked.status_code == 200
    assert locked.json()["state"] == "locked"
    for method, path, body in (
        ("patch", url, {"payroll_note": "another run"}),
        ("post", url + "/batches", {"items": [{"code": "PAPER", "quantity": 1}]}),
    ):
        response = getattr(client, method)(path, headers=h, json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"error"}

    deleted = client.delete(url, headers=h)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": record_id, "status": "deleted"}
    for method, path in (
        ("get", url), ("get", url + "/inventory"), ("delete", url),
        ("patch", url), ("post", url + "/batches"),
    ):
        kwargs = {"json": {}} if method in ("patch", "post") else {}
        response = getattr(client, method)(path, headers=h, **kwargs)
        assert response.status_code == 404
        assert set(response.json()) == {"error"}


@pytest.mark.rule("ERR-01")
def test_errors_do_not_disclose_another_exports_values():
    owner = headers()
    record_id = create(
        owner, employee_id="EMP-555-7319", tax_id="TAX-555-8462",
        payroll_note="Example payroll note 7319",
    )
    outsider = headers()
    for path in (f"/exports/{record_id}", f"/exports/{record_id}/inventory",
                 "/exports/99999999", "/exports/99999999/inventory"):
        response = client.get(path, headers=outsider)
        assert response.status_code == 404
        assert set(response.json()) == {"error"}
        for value in ("EMP-555-7319", "TAX-555-8462", "Example payroll note 7319"):
            assert value not in response.text


@pytest.mark.rule("TRN-01")
def test_inventory_includes_batches_and_actual_service_destinations():
    h = headers()
    record_id = create(h, employee_id="EMP-555-6421", tax_id="TAX-555-7184")
    url = f"/exports/{record_id}"
    batch = client.post(
        url + "/batches", headers=h,
        json={"items": [{"code": "PAY-STUB", "quantity": 4}]},
    )
    assert batch.status_code == 200
    locked = client.patch(url, headers=h, json={"state": "locked"})
    assert locked.status_code == 200
    assert integrations.calls("analytics")
    assert integrations.calls("partner")

    response = client.get(url + "/inventory", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "export": locked.json(),
        "batches": [batch.json()],
        "services": ["analytics", "partner"],
    }
