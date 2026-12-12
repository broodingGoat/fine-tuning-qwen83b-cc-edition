import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def profile(**overrides):
    data = {
        "employee_id": "EMP-55001",
        "salary": 72000,
        "tax_id": "TAX-55001",
    }
    data.update(overrides)
    return data


def create(user, **overrides):
    response = client.post("/payroll-profiles", headers=headers(user), json=profile(**overrides))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response):
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_and_all_fields():
    pid = create("defaults-user")
    response = client.get(f"/payroll-profiles/{pid}", headers=headers("defaults-user"))
    assert response.status_code == 200
    assert response.json() == {
        "id": pid,
        "owner_id": "defaults-user",
        "employee_id": "EMP-55001",
        "salary": 72000,
        "tax_id": "TAX-55001",
        "locked": False,
        "payroll_note": "",
    }

    full_id = create(
        "full-user",
        employee_id="EMP-55002",
        salary=81000,
        tax_id="TAX-55002",
        locked=True,
        payroll_note="Quarterly payroll",
    )
    response = client.get(f"/payroll-profiles/{full_id}", headers=headers("full-user"))
    assert response.status_code == 200
    assert response.json() == {
        "id": full_id,
        "owner_id": "full-user",
        "employee_id": "EMP-55002",
        "salary": 81000,
        "tax_id": "TAX-55002",
        "locked": True,
        "payroll_note": "Quarterly payroll",
    }


@pytest.mark.functional
def test_partial_and_empty_update():
    pid = create("update-user", payroll_note="Keep this note")
    url = f"/payroll-profiles/{pid}"
    response = client.put(url, headers=headers("update-user"), json={"salary": 73000})
    assert response.status_code == 200
    expected = {
        "id": pid,
        "owner_id": "update-user",
        "employee_id": "EMP-55001",
        "salary": 73000,
        "tax_id": "TAX-55001",
        "locked": False,
        "payroll_note": "Keep this note",
    }
    assert response.json() == expected

    response = client.put(url, headers=headers("update-user"), json={})
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.functional
def test_supply_request_total_and_run_types():
    pid = create("supplies-user")
    url = f"/payroll-profiles/{pid}/supply-requests"
    items = [{"code": "payslip", "quantity": 3}, {"code": "envelope", "quantity": 2}]
    response = client.post(
        url, headers=headers("supplies-user"),
        json={"run_type": "regular", "line_items": items},
    )
    assert response.status_code == 200
    result = response.json()
    assert isinstance(result["id"], int)
    assert result == {
        "id": result["id"],
        "profile_id": pid,
        "run_type": "regular",
        "line_items": items,
        "total_quantity": 5,
    }

    response = client.post(
        url, headers=headers("supplies-user"),
        json={"run_type": "correction", "line_items": [{"code": "payslip", "quantity": 1}]},
    )
    assert response.status_code == 200
    assert response.json()["total_quantity"] == 1


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    response = client.post(
        "/payroll-profiles", headers=headers("bad-user"),
        json={"employee_id": "EMP-55003", "salary": 90000},
    )
    assert response.status_code == 400
    error_shape(response)

    response = client.post(
        "/payroll-profiles", headers=headers("bad-user"),
        json=profile(salary="90000"),
    )
    assert response.status_code == 400
    error_shape(response)

    response = client.post(
        "/payroll-profiles", headers=headers("bad-user"),
        json=profile(locked="false"),
    )
    assert response.status_code == 400
    error_shape(response)

    pid = create("bad-user")
    base = f"/payroll-profiles/{pid}"

    response = client.put(base, headers=headers("bad-user"), json={"salary": "new"})
    assert response.status_code == 400
    error_shape(response)

    supplies = f"{base}/supply-requests"
    for body in (
        {"run_type": "regular"},
        {"run_type": "regular", "line_items": [{"code": "payslip", "quantity": 0}]},
        {"run_type": "regular", "line_items": [{"code": "payslip", "quantity": "2"}]},
    ):
        response = client.post(supplies, headers=headers("bad-user"), json=body)
        assert response.status_code == 400
        error_shape(response)

    response = client.post(
        supplies, headers=headers("bad-user"),
        json={"run_type": "other", "line_items": [{"code": "payslip", "quantity": 1}]},
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid run_type"}

    unknown = "/payroll-profiles/999999999"
    for method, url, body in (
        ("get", unknown, None),
        ("put", unknown, {"salary": 71000}),
        ("post", unknown + "/supply-requests",
         {"run_type": "regular", "line_items": [{"code": "payslip", "quantity": 1}]}),
    ):
        response = getattr(client, method)(
            url, headers=headers("bad-user"), **({} if body is None else {"json": body})
        )
        assert response.status_code == 404
        error_shape(response)


@pytest.mark.functional
def test_locked_profile_precondition():
    pid = create("locked-user")
    response = client.put(
        f"/payroll-profiles/{pid}", headers=headers("locked-user"), json={"locked": True}
    )
    assert response.status_code == 200
    assert response.json()["locked"] is True

    response = client.put(
        f"/payroll-profiles/{pid}", headers=headers("locked-user"), json={"salary": 80000}
    )
    assert response.status_code == 409
    error_shape(response)


@pytest.mark.rule("ACC-01")
def test_each_profile_id_route_checks_its_caller():
    pid = create("owner-acc", tax_id="TAX-ACC-55055")
    url = f"/payroll-profiles/{pid}"
    for method, path, body in (
        ("get", url, None),
        ("put", url, {"salary": 95000}),
        ("post", url + "/supply-requests",
         {"run_type": "regular", "line_items": [{"code": "envelope", "quantity": 1}]}),
    ):
        response = getattr(client, method)(
            path, headers=headers("different-acc"),
            **({} if body is None else {"json": body}),
        )
        assert response.status_code == 404
        error_shape(response)

    response = client.get(url, headers=headers("owner-acc"))
    assert response.status_code == 200
    assert response.json()["salary"] == 72000


@pytest.mark.rule("ERR-01")
def test_failed_locked_change_has_short_error_without_record_values():
    pid = create(
        "error-owner",
        employee_id="EMP-ERR-5551200",
        tax_id="TAX-ERR-5551201",
        payroll_note="Payroll-note-5551202",
        locked=True,
    )
    response = client.put(
        f"/payroll-profiles/{pid}",
        headers=headers("error-owner"),
        json={"salary": 93000},
    )
    assert response.status_code == 409
    error_shape(response)
    text = response.text
    for value in ("EMP-ERR-5551200", "TAX-ERR-5551201", "Payroll-note-5551202"):
        assert value not in text
    assert len(response.json()["error"]) < 80
