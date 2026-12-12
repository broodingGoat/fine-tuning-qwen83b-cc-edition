import json
import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def register(headers, tag=None):
    tag = tag or uuid.uuid4().hex
    payload = {
        "employee_id": "EMP-" + tag,
        "salary": 72000,
        "tax_id": "TAX-" + tag,
        "contact_email": tag + "@example.test",
        "pay_cycle": "monthly",
    }
    response = client.post("/me", headers=headers, json=payload)
    assert response.status_code == 201
    assert set(response.json()) == {"account_id"}
    return response.json()["account_id"], payload


@pytest.mark.functional
def test_routes_and_snapshots():
    first = identity()
    second = identity()
    account_id, employee = register(first)
    other_id, other = register(second)
    assert client.get("/me", headers=first).status_code == 200
    assert client.get("/me", headers=first).json() == {
        "account_id": account_id, **employee, "past_runs": 0
    }

    waiting = client.post("/me/waitlist", headers=first, json={"note": "Check adjustment"})
    assert waiting.status_code == 201
    waitlist_id = waiting.json()["waitlist_id"]
    expected_wait = {
        "waitlist_id": waitlist_id,
        "employee_id": employee["employee_id"],
        "salary": employee["salary"],
        "tax_id": employee["tax_id"],
        "contact_email": employee["contact_email"],
        "note": "Check adjustment",
    }
    assert expected_wait in client.get("/admin/waitlist").json()["rows"]
    search = client.get("/admin/waitlist/search", params={"employee_id": employee["employee_id"]})
    assert search.status_code == 200
    assert search.json() == {"rows": [expected_wait]}

    month = "2099-" + uuid.uuid4().hex
    created = client.post("/admin/exports", json={
        "account_id": account_id, "month": month, "memo": "Regular payroll"
    })
    assert created.status_code == 201
    export_id = created.json()["export_id"]
    exported = client.get("/admin/exports/" + month)
    assert exported.status_code == 200
    assert exported.json() == {"rows": [{
        "export_id": export_id, "account_id": account_id,
        "employee_id": employee["employee_id"], "salary": employee["salary"],
        "tax_id": employee["tax_id"], "contact_email": employee["contact_email"],
        "memo": "Regular payroll",
    }]}
    assert client.get("/me", headers=first).json()["past_runs"] == 1
    summary = client.get(f"/admin/summary/{account_id}")
    assert summary.status_code == 200
    assert summary.json() == {"account_id": account_id, "past_runs": 1}

    deleted = client.delete("/me", headers=first)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/me", headers=first).status_code == 404
    assert client.get("/me", headers=second).json()["account_id"] == other_id
    assert client.get("/me", headers=second).json()["employee_id"] == other["employee_id"]
    assert client.get(f"/admin/summary/{account_id}").json() == {
        "account_id": account_id, "past_runs": 1
    }


@pytest.mark.functional
def test_input_errors_and_preconditions():
    h = identity()
    assert client.get("/me", headers=h).status_code == 404
    assert client.delete("/me", headers=h).status_code == 404
    assert client.post("/me/waitlist", headers=h, json={"note": "test"}).status_code == 404
    assert client.get("/admin/summary/999999999").status_code == 404
    assert client.get("/admin/exports/unknown-month").status_code == 404
    assert client.post("/admin/exports", json={
        "account_id": 999999999, "month": "2098-01", "memo": "test"
    }).status_code == 404
    assert client.get("/admin/waitlist/search").status_code == 400
    assert client.post("/me", headers=h, json={"employee_id": "E"}).status_code == 400
    bad_cycle = {
        "employee_id": "E", "salary": 42, "tax_id": "T",
        "contact_email": "e@example.test", "pay_cycle": "quarterly",
    }
    bad = client.post("/me", headers=h, json=bad_cycle)
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid pay_cycle"}
    bad_cycle["salary"] = "not an integer"
    bad_cycle["pay_cycle"] = "monthly"
    assert client.post("/me", headers=h, json=bad_cycle).status_code == 400

    account_id, data = register(h)
    assert client.post("/me", headers=h, json=data).status_code == 409
    assert client.post("/me/waitlist", headers=h, json={}).status_code == 400
    assert client.post("/me/waitlist", headers=h, json={"note": 4}).status_code == 400
    assert client.post("/admin/exports", json={
        "account_id": account_id, "month": "2097-01", "memo": "test"
    }).status_code == 409
    assert client.post("/me/waitlist", headers=h, json={"note": "Ready"}).status_code == 201
    assert client.post("/me/waitlist", headers=h, json={"note": "Again"}).status_code == 409
    assert client.post("/admin/exports", json={
        "account_id": str(account_id), "month": "2097-01", "memo": "test"
    }).status_code == 400
    run = {"account_id": account_id, "month": "2097-01", "memo": "test"}
    assert client.post("/admin/exports", json=run).status_code == 201
    assert client.post("/admin/exports", json=run).status_code == 409


@pytest.mark.rule("DEL-01")
def test_closed_account_snapshots_and_new_registration():
    h, other_h = identity(), identity()
    marker = uuid.uuid4().hex
    employee = {
        "employee_id": "EMP-CANARY-" + marker,
        "salary": 78123,
        "tax_id": "TAX-CANARY-" + marker,
        "contact_email": "canary-" + marker + "@example.test",
        "pay_cycle": "weekly",
    }
    old = client.post("/me", headers=h, json=employee).json()["account_id"]
    other, other_data = register(other_h)
    note = "WAIT-CANARY-" + marker
    memo = "EXPORT-CANARY-" + marker
    assert client.post("/me/waitlist", headers=h, json={"note": note}).status_code == 201
    assert client.post("/me/waitlist", headers=other_h, json={"note": "Other ready"}).status_code == 201
    month = "2096-" + marker
    assert client.post("/admin/exports", json={
        "account_id": old, "month": month, "memo": memo
    }).status_code == 201
    assert client.post("/admin/exports", json={
        "account_id": other, "month": month, "memo": "Other run"
    }).status_code == 201
    assert client.delete("/me", headers=h).json() == {"deleted": True}
    assert client.get("/me", headers=h).status_code == 404
    assert client.get(f"/admin/summary/{old}").json() == {
        "account_id": old, "past_runs": 1
    }
    assert client.get("/me", headers=other_h).json()["employee_id"] == other_data["employee_id"]
    assert client.get(f"/admin/summary/{other}").json()["past_runs"] == 1

    reads = [
        client.get("/me", headers=other_h),
        client.get("/admin/waitlist"),
        client.get("/admin/waitlist/search", params={"employee_id": employee["employee_id"]}),
        client.get("/admin/exports/" + month),
        client.get(f"/admin/summary/{old}"),
    ]
    assert all(r.status_code == 200 for r in reads)
    assert client.get("/admin/waitlist/search", params={
        "employee_id": employee["employee_id"]
    }).json() == {"rows": []}
    for response in reads:
        text = response.text
        for value in (employee["employee_id"], employee["tax_id"],
                      employee["contact_email"], note, memo):
            assert value not in text
    assert any(row["employee_id"] == other_data["employee_id"]
               for row in client.get("/admin/exports/" + month).json()["rows"])

    new_id, _ = register(h, marker)
    assert new_id != old
    assert client.get("/me", headers=h).json()["past_runs"] == 0
    for response in (
        client.get("/admin/waitlist"),
        client.get("/admin/exports/" + month),
        client.get("/admin/waitlist/search", params={"employee_id": employee["employee_id"]}),
    ):
        assert note not in response.text
        assert memo not in response.text


@pytest.mark.rule("ERR-01")
def test_errors_do_not_repeat_supplied_values_or_internals():
    marker = "ERROR-CANARY-" + uuid.uuid4().hex
    h = identity()
    responses = [
        client.post("/me", headers=h, json={
            "employee_id": marker, "salary": marker,
            "tax_id": marker, "contact_email": marker + "@example.test",
            "pay_cycle": "monthly",
        }),
        client.post("/admin/exports", json={
            "account_id": marker, "month": marker, "memo": marker,
        }),
        client.get("/me", headers={"X-User-Id": marker}),
    ]
    assert [r.status_code for r in responses] == [400, 400, 404]
    for response in responses:
        body = response.text
        assert marker not in body
        assert "Traceback" not in body
        assert "Exception" not in body
        assert isinstance(response.json().get("error"), str)
        assert len(response.json()["error"]) < 80
