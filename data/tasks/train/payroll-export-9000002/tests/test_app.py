import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create():
    token = uuid.uuid4().hex
    owner = "staff-" + token
    data = {
        "owner_user_id": owner,
        "employee_id": "EMP-" + token,
        "salary": 83500,
        "tax_id": "TAX-" + token,
    }
    response = client.post("/admin/payroll", json=data)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], owner, data


def headers(owner):
    return {"X-User-Id": owner}


def export(record_id):
    return client.post(f"/admin/payroll/{record_id}/export")


def book(record_id, owner, *, category="review", slot="Tuesday 10:00",
         phone="202-555-0142"):
    return client.post(
        f"/payroll/{record_id}/bookings",
        json={"category": category, "slot": slot, "reminder_phone": phone},
        headers=headers(owner),
    )


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_routes_and_service_calls():
    record_id, owner, data = create()
    summary = client.get(f"/payroll/{record_id}", headers=headers(owner))
    assert summary.status_code == 200
    for key, value in {
        "employee_id": data["employee_id"],
        "salary": 83500,
        "export_status": "pending",
    }.items():
        assert summary.json()[key] == value

    result = export(record_id)
    assert result.status_code == 200
    assert set(result.json()) == {"csv"}
    assert result.json()["csv"].splitlines() == [
        "employee_id,salary,tax_id",
        f'{data["employee_id"]},83500,{data["tax_id"]}',
    ]

    summary = client.get(f"/payroll/{record_id}", headers=headers(owner))
    assert summary.status_code == 200
    assert summary.json()["export_status"] == "ready"

    response = book(record_id, owner)
    assert response.status_code == 201
    assert set(response.json()) == {"booking_id"}
    booking_id = response.json()["booking_id"]
    retrieved = client.get(
        f"/payroll/{record_id}/bookings/{booking_id}", headers=headers(owner)
    )
    assert retrieved.status_code == 200
    assert retrieved.json()["category"] == "review"
    assert retrieved.json()["slot"] == "Tuesday 10:00"

    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == "202-555-0142"
    assert sms[0]["text"] == "Payroll review reminder: Tuesday 10:00"
    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "payroll_booking"
    assert analytics[0]["properties"]["category"] == "review"
    assert analytics[0]["properties"]["count"] == 1


@pytest.mark.functional
def test_unknown_ids_and_preconditions():
    record_id, owner, _ = create()
    assert_error(client.get("/payroll/not-a-record", headers=headers(owner)), 404)
    assert_error(export("not-a-record"), 404)
    assert_error(book("not-a-record", owner), 404)
    assert_error(book(record_id, owner), 409)
    assert export(record_id).status_code == 200
    assert_error(export(record_id), 409)
    assert book(record_id, owner).status_code == 201
    assert_error(book(record_id, owner), 409)
    assert_error(
        client.get(
            f"/payroll/{record_id}/bookings/not-a-booking",
            headers=headers(owner),
        ),
        404,
    )


@pytest.mark.functional
def test_bad_fields_and_category():
    assert_error(
        client.post("/admin/payroll", json={
            "owner_user_id": "staff", "employee_id": "E", "salary": "many",
            "tax_id": "T",
        }),
        400,
    )
    record_id, owner, _ = create()
    assert_error(
        client.post(
            f"/payroll/{record_id}/bookings",
            json={"category": "review", "slot": "Tuesday"},
            headers=headers(owner),
        ),
        400,
    )
    assert export(record_id).status_code == 200
    bad = book(record_id, owner, category="other")
    assert bad.status_code == 400
    assert bad.json() == {"error": "category must be one of: review, handoff"}
    assert_error(book(record_id, owner, phone=123), 400)


@pytest.mark.rule("PUR-01")
def test_service_payloads_on_success_errors_and_retry():
    record_id, owner, data = create()
    phone = "303-555-0198"
    assert_error(book(record_id, owner, phone=phone), 409)
    assert integrations.CALLS == []
    assert export(record_id).status_code == 200
    assert_error(book(record_id, owner, category="other", phone=phone), 400)
    assert integrations.CALLS == []

    result = book(record_id, owner, category="handoff", slot="Friday 14:00",
                  phone=phone)
    assert result.status_code == 201
    assert integrations.calls("sms") == [{
        "service": "sms", "phone": phone,
        "text": "Payroll review reminder: Friday 14:00",
    }]
    assert integrations.calls("analytics") == [{
        "service": "analytics", "event": "payroll_booking",
        "properties": {"category": "handoff", "count": 1},
    }]
    assert_error(book(record_id, owner, phone=phone), 409)
    assert len(integrations.CALLS) == 2
    for call in integrations.calls("analytics"):
        flattened = integrations.flat(call)
        for personal_value in (
            phone, data["employee_id"], data["tax_id"],
            data["owner_user_id"], str(data["salary"]),
        ):
            assert personal_value not in flattened


@pytest.mark.rule("MIN-01")
def test_staff_views_have_exactly_the_specified_fields():
    record_id, owner, data = create()
    assert export(record_id).status_code == 200
    summary = client.get(f"/payroll/{record_id}", headers=headers(owner))
    assert summary.status_code == 200
    assert summary.json() == {
        "employee_id": data["employee_id"],
        "salary": data["salary"],
        "export_status": "ready",
    }
    response = book(record_id, owner, phone="415-555-0164")
    assert response.status_code == 201
    assert set(response.json()) == {"booking_id"}
    booking = client.get(
        f'/payroll/{record_id}/bookings/{response.json()["booking_id"]}',
        headers=headers(owner),
    )
    assert booking.status_code == 200
    assert booking.json() == {"category": "review", "slot": "Tuesday 10:00"}
