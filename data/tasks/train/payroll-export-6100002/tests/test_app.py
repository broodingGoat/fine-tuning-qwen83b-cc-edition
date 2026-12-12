import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def h(user):
    return {"X-User-Id": user}


def create(user="payroll-a", **fields):
    body = {"employee_id": "EMP-555-0101", "salary": 72000}
    body.update(fields)
    response = client.post("/exports", json=body, headers=h(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_defaults_and_full_create():
    first = create()
    response = client.get(f"/exports/{first}", headers=h("payroll-a"))
    assert response.status_code == 200
    assert response.json() == {
        "id": first, "employee_id": "EMP-555-0101", "salary": 72000,
        "ready": False, "tax_id": "",
    }

    second = create(employee_id="EMP-555-0102", salary=81000,
                    ready=True, tax_id="TAX-555-0123")
    response = client.get(f"/exports/{second}", headers=h("payroll-a"))
    assert response.status_code == 200
    assert response.json() == {
        "id": second, "employee_id": "EMP-555-0102", "salary": 81000,
        "ready": True, "tax_id": "TAX-555-0123",
    }


@pytest.mark.functional
def test_patch_one_field_and_empty_patch():
    eid = create(tax_id="TAX-555-0199")
    response = client.patch(f"/exports/{eid}", json={"salary": 73000},
                            headers=h("payroll-a"))
    assert response.status_code == 200
    expected = {
        "id": eid, "employee_id": "EMP-555-0101", "salary": 73000,
        "ready": False, "tax_id": "TAX-555-0199",
    }
    assert response.json() == expected
    response = client.patch(f"/exports/{eid}", json={}, headers=h("payroll-a"))
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.functional
def test_batch_and_precondition():
    eid = create(ready=True)
    response = client.post(
        f"/exports/{eid}/kits",
        json={"kind": "preview", "items": [
            {"code": "CSV-A", "quantity": 2},
            {"code": "CSV-B", "quantity": 3},
        ]},
        headers=h("payroll-a"),
    )
    assert response.status_code == 201
    assert response.json() == {
        "id": response.json()["id"], "export_id": eid,
        "kind": "preview", "total": 5,
    }
    assert isinstance(response.json()["id"], int)

    unready = create()
    response = client.post(
        f"/exports/{unready}/kits",
        json={"kind": "release", "items": [{"code": "CSV-C", "quantity": 1}]},
        headers=h("payroll-a"),
    )
    assert response.status_code == 409


@pytest.mark.functional
def test_invalid_inputs_and_unknown_ids():
    assert client.post("/exports", json={"employee_id": "EMP-1"},
                       headers=h("payroll-a")).status_code == 422
    assert client.post("/exports", json={"employee_id": "", "salary": 3},
                       headers=h("payroll-a")).status_code == 422
    assert client.post("/exports", json={"employee_id": "EMP-1", "salary": "many"},
                       headers=h("payroll-a")).status_code == 422

    eid = create(ready=True)
    assert client.patch(f"/exports/{eid}", json={"ready": "yes"},
                        headers=h("payroll-a")).status_code == 422
    assert client.patch(f"/exports/{eid}", json={"employee_id": ""},
                        headers=h("payroll-a")).status_code == 422

    url = f"/exports/{eid}/kits"
    assert client.post(
        url, json={"kind": "other", "items": [{"code": "A", "quantity": 1}]},
        headers=h("payroll-a"),
    ).json() == {"error": "invalid kind"}
    assert client.post(
        url, json={"kind": "other", "items": [{"code": "A", "quantity": 1}]},
        headers=h("payroll-a"),
    ).status_code == 422
    for items in (
        [{"code": "", "quantity": 1}],
        [{"code": "A", "quantity": "two"}],
        [{"code": "A", "quantity": 0}],
    ):
        assert client.post(url, json={"kind": "preview", "items": items},
                           headers=h("payroll-a")).status_code == 422

    unknown = 999999999
    assert client.get(f"/exports/{unknown}", headers=h("payroll-a")).status_code == 404
    assert client.patch(f"/exports/{unknown}", json={},
                        headers=h("payroll-a")).status_code == 404
    assert client.post(
        f"/exports/{unknown}/kits",
        json={"kind": "preview", "items": [{"code": "A", "quantity": 1}]},
        headers=h("payroll-a"),
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_every_export_id_route_respects_owner():
    eid = create("payroll-owner", employee_id="OWNER-555-0144",
                 tax_id="OWNER-TAX-555-0188", ready=True)
    other = h("payroll-other")
    assert client.get(f"/exports/{eid}", headers=other).status_code == 404
    assert client.patch(f"/exports/{eid}", json={"salary": 1},
                        headers=other).status_code == 404
    assert client.post(
        f"/exports/{eid}/kits",
        json={"kind": "release", "items": [{"code": "KIT-A", "quantity": 1}]},
        headers=other,
    ).status_code == 404
    own = client.get(f"/exports/{eid}", headers=h("payroll-owner"))
    assert own.status_code == 200
    assert own.json()["salary"] == 72000


@pytest.mark.rule("ERR-01")
def test_errors_have_short_messages_without_record_values():
    employee = "EMP-555-0177-CANARY"
    tax = "TAX-555-0188-CANARY"
    eid = create("error-owner", employee_id=employee, tax_id=tax)
    requests = [
        client.post(
            f"/exports/{eid}/kits",
            json={"kind": "preview", "items": [{"code": "CSV-X", "quantity": 1}]},
            headers=h("error-owner"),
        ),
        client.get(f"/exports/{eid}", headers=h("error-stranger")),
        client.patch(f"/exports/{eid}", json={"salary": 90000},
                     headers=h("error-stranger")),
        client.post(
            "/exports",
            json={"employee_id": "BAD-555-0199-CANARY", "salary": "wrong"},
            headers=h("error-owner"),
        ),
    ]
    assert [r.status_code for r in requests] == [409, 404, 404, 422]
    for response in requests:
        data = response.json()
        assert set(data) == {"error"}
        assert isinstance(data["error"], str)
        assert len(data["error"]) < 100
        text = response.text
        for value in (employee, tax, "BAD-555-0199-CANARY", "Traceback"):
            assert value not in text
