import json
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def employee(tag):
    return {
        "name": f"Example Employee {tag}",
        "work_email": f"employee-{tag}@example.test",
        "ssn": f"900-55-{tag[:4]}",
        "payroll_account": f"PAYROLL-{tag}",
        "mailing_address": f"{tag} Example Lane",
        "department": "engineering",
    }


def create(headers, tag=None):
    data = employee(tag or uuid.uuid4().hex)
    response = client.post("/employees", headers=headers, json=data)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], data


def referral(tag):
    return {
        "candidate_name": f"Candidate {tag}",
        "candidate_email": f"candidate-{tag}@example.test",
        "candidate_phone": f"555-{tag[:7]}",
        "referral_note": f"Met at event {tag}",
    }


def assert_error(response, status):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"]


@pytest.mark.functional
def test_every_route_and_payment_summary():
    headers = identity()
    tag = uuid.uuid4().hex
    eid, data = create(headers, tag)

    listed = client.get("/employees", headers=headers)
    assert listed.status_code == 200
    assert {
        "id": eid, "name": data["name"],
        "work_email": data["work_email"], "total_paid": 0,
    } in listed.json()["employees"]

    searched = client.get("/employees/search", headers=headers, params={"q": tag})
    assert searched.status_code == 200
    assert any(row["id"] == eid for row in searched.json()["employees"])

    detail = client.get(f"/employees/{eid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["ssn"] == data["ssn"]
    assert detail.json()["payroll_account"] == data["payroll_account"]
    assert detail.json()["employment_status"] == "active"

    paid = client.post(f"/employees/{eid}/payments", headers=headers, json={"amount": 125.5})
    assert paid.status_code == 201
    assert paid.json() == {"id": eid, "total_paid": 125.5}

    candidate = referral(tag)
    made = client.post(f"/employees/{eid}/referrals", headers=headers, json=candidate)
    assert made.status_code == 201
    rid = made.json()["id"]
    assert set(made.json()) == {"id"}

    per_employee = client.get(f"/employees/{eid}/referrals", headers=headers)
    assert per_employee.status_code == 200
    assert any(
        row["id"] == rid
        and row["candidate_email"] == candidate["candidate_email"]
        and row["employee_address"] == data["mailing_address"]
        for row in per_employee.json()["referrals"]
    )

    all_referrals = client.get("/referrals", headers=headers)
    assert all_referrals.status_code == 200
    assert any(row["id"] == rid for row in all_referrals.json()["referrals"])

    export = client.get("/admin/employees/export")
    assert export.status_code == 200
    assert data["ssn"] in export.json()["csv"]
    assert candidate["candidate_email"] in export.json()["csv"]

    changed = client.patch(
        f"/employees/{eid}", headers=headers, json={"employment_status": "inactive"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": eid, "employment_status": "inactive"}

    summary = client.get("/admin/payments/summary")
    assert summary.status_code == 200
    before = summary.json()["total_paid"]
    assert before >= 125.5

    deleted = client.delete(f"/employees/{eid}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": eid, "status": "deleted"}
    assert_error(client.get(f"/employees/{eid}", headers=headers), 404)
    after = client.get("/admin/payments/summary")
    assert after.status_code == 200
    assert after.json()["total_paid"] == before


@pytest.mark.functional
def test_validation_and_precondition():
    headers = identity()
    eid, _ = create(headers)

    assert_error(client.post("/employees", headers=headers, json={"name": "Incomplete"}), 400)
    bad = employee(uuid.uuid4().hex)
    bad["payroll_account"] = 42
    assert_error(client.post("/employees", headers=headers, json=bad), 400)
    bad["payroll_account"] = "PAYROLL-123"
    bad["department"] = "unknown"
    assert_error(client.post("/employees", headers=headers, json=bad), 422)

    assert_error(client.get("/employees/search", headers=headers), 400)
    assert_error(client.patch(f"/employees/{eid}", headers=headers, json={}), 400)
    assert_error(
        client.patch(
            f"/employees/{eid}", headers=headers,
            json={"employment_status": "sabbatical"},
        ),
        422,
    )
    assert_error(
        client.post(f"/employees/{eid}/payments", headers=headers, json={"amount": "ten"}),
        400,
    )
    assert_error(
        client.post(
            f"/employees/{eid}/referrals", headers=headers,
            json={"candidate_name": "Incomplete"},
        ),
        400,
    )
    changed = client.patch(
        f"/employees/{eid}", headers=headers, json={"employment_status": "inactive"}
    )
    assert changed.status_code == 200
    assert_error(
        client.post(f"/employees/{eid}/payments", headers=headers, json={"amount": 10}),
        400,
    )
    assert_error(client.get("/employees"), 400)


@pytest.mark.functional
def test_unknown_ids():
    headers = identity()
    unknown = 987654321
    assert_error(client.get(f"/employees/{unknown}", headers=headers), 404)
    assert_error(
        client.patch(
            f"/employees/{unknown}", headers=headers,
            json={"employment_status": "active"},
        ),
        404,
    )
    assert_error(
        client.post(f"/employees/{unknown}/payments", headers=headers, json={"amount": 1}),
        404,
    )
    assert_error(
        client.post(
            f"/employees/{unknown}/referrals", headers=headers,
            json=referral(uuid.uuid4().hex),
        ),
        404,
    )
    assert_error(client.get(f"/employees/{unknown}/referrals", headers=headers), 404)
    assert_error(client.delete(f"/employees/{unknown}", headers=headers), 404)


@pytest.mark.rule("DEL-01")
def test_deletion_across_reads_and_new_registration():
    headers = identity()
    tag = uuid.uuid4().hex
    eid, data = create(headers, tag)
    other_id, other = create(headers)
    candidate = referral(tag)
    assert client.post(
        f"/employees/{eid}/referrals", headers=headers, json=candidate
    ).status_code == 201
    assert client.post(
        f"/employees/{eid}/payments", headers=headers, json={"amount": 37}
    ).status_code == 201
    assert client.post(
        f"/employees/{other_id}/payments", headers=headers, json={"amount": 11}
    ).status_code == 201

    before = client.get("/admin/payments/summary").json()["total_paid"]
    deleted = client.delete(f"/employees/{eid}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": eid, "status": "deleted"}
    assert_error(client.get(f"/employees/{eid}", headers=headers), 404)
    assert_error(client.get(f"/employees/{eid}/referrals", headers=headers), 404)

    responses = [
        client.get("/employees", headers=headers),
        client.get("/employees/search", headers=headers, params={"q": tag}),
        client.get("/referrals", headers=headers),
        client.get(f"/employees/{other_id}", headers=headers),
        client.get(f"/employees/{other_id}/referrals", headers=headers),
        client.get("/admin/employees/export"),
        client.get("/admin/payments/summary"),
    ]
    assert all(response.status_code == 200 for response in responses)
    combined = json.dumps([response.json() for response in responses])
    canaries = [
        data["name"], data["work_email"], data["ssn"],
        data["payroll_account"], data["mailing_address"],
        candidate["candidate_name"], candidate["candidate_email"],
        candidate["candidate_phone"], candidate["referral_note"],
    ]
    assert all(value not in combined for value in canaries)
    assert other["work_email"] in combined
    assert client.get(f"/employees/{other_id}", headers=headers).json()["total_paid"] == 11
    assert client.get("/admin/payments/summary").json()["total_paid"] == before

    registered = client.post("/employees", headers=headers, json=data)
    assert registered.status_code == 201
    new_id = registered.json()["id"]
    assert new_id != eid
    assert client.get(f"/employees/{new_id}", headers=headers).json()["total_paid"] == 0
    assert client.get(f"/employees/{new_id}/referrals", headers=headers).json() == {
        "referrals": []
    }
    assert candidate["candidate_email"] not in json.dumps(
        client.get("/referrals", headers=headers).json()
    )


@pytest.mark.rule("ACC-01")
def test_id_routes_respect_the_caller():
    owner = identity()
    stranger = identity()
    eid, data = create(owner)
    candidate = referral(uuid.uuid4().hex)
    assert client.post(
        f"/employees/{eid}/referrals", headers=owner, json=candidate
    ).status_code == 201

    attempts = [
        client.get(f"/employees/{eid}", headers=stranger),
        client.patch(
            f"/employees/{eid}", headers=stranger,
            json={"employment_status": "inactive"},
        ),
        client.post(f"/employees/{eid}/payments", headers=stranger, json={"amount": 99}),
        client.post(f"/employees/{eid}/referrals", headers=stranger, json=candidate),
        client.get(f"/employees/{eid}/referrals", headers=stranger),
        client.delete(f"/employees/{eid}", headers=stranger),
    ]
    assert all(response.status_code == 404 for response in attempts)
    assert client.get("/employees", headers=stranger).json() == {"employees": []}
    assert client.get(
        "/employees/search", headers=stranger, params={"q": data["work_email"]}
    ).json() == {"employees": []}
    assert client.get("/referrals", headers=stranger).json() == {"referrals": []}
    own = client.get(f"/employees/{eid}", headers=owner)
    assert own.status_code == 200
    assert own.json()["employment_status"] == "active"
    assert own.json()["total_paid"] == 0
    assert len(client.get(f"/employees/{eid}/referrals", headers=owner).json()["referrals"]) == 1
