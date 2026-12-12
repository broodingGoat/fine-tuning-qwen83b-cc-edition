import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def unique():
    return uuid.uuid4().hex


def form(**changes):
    tag = unique()
    data = {
        "employee_name": "Avery " + tag,
        "social_security_number": "999-12-" + tag[:4],
        "payroll_routing_number": "021000021",
        "payroll_account_number": "ACCT-" + tag,
        "home_address": "17 Example Lane " + tag,
        "orientation_reminder_phone": "202-555-0148",
        "orientation_slot": "Tuesday at 10:00 " + tag,
        "phase": "ready",
    }
    data.update(changes)
    return data


def create(data=None, user="employee-a"):
    return client.post(
        "/onboarding",
        json=form() if data is None else data,
        headers={"X-User-Id": user},
    )


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)


@pytest.mark.functional
def test_form_routes_and_reminder():
    data = form()
    made = create(data)
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    form_id = made.json()["id"]

    viewed = client.get(
        f"/onboarding/{form_id}", headers={"X-User-Id": "employee-a"}
    )
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": form_id,
        "employee_name": data["employee_name"],
        "orientation_slot": data["orientation_slot"],
        "phase": "ready",
    }

    sent = client.post(
        f"/onboarding/{form_id}/reminder",
        json={},
        headers={"X-User-Id": "employee-a"},
    )
    assert sent.status_code == 200
    assert sent.json() == {"id": form_id, "status": "sent"}
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": data["orientation_reminder_phone"],
        "text": f"Orientation appointment reminder for form {form_id}.",
    }]


@pytest.mark.functional
def test_weekly_report_and_failures():
    assert create().status_code == 201
    week = "week-" + unique()
    made = client.post("/admin/reports", json={"week": week})
    assert made.status_code == 201
    assert set(made.json()) == {"id", "count"}
    assert isinstance(made.json()["count"], int)
    assert made.json()["count"] >= 1
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "onboarding-ops",
        "data": {"id": made.json()["id"], "count": made.json()["count"]},
    }]

    error_shape(client.post("/admin/reports", json={"week": week}), 409)
    error_shape(client.post("/admin/reports", json={}), 400)
    error_shape(client.post("/admin/reports", json={"week": 17}), 400)
    error_shape(create(form(phase="waiting")), 422)
    error_shape(create({"employee_name": "Avery"}), 400)
    error_shape(
        client.get("/onboarding/not-a-form", headers={"X-User-Id": "employee-a"}),
        404,
    )

    draft = create(form(phase="draft"))
    assert draft.status_code == 201
    error_shape(
        client.post(
            f"/onboarding/{draft.json()['id']}/reminder",
            json={},
            headers={"X-User-Id": "employee-a"},
        ),
        409,
    )


@pytest.mark.rule("PUR-01")
def test_service_payloads_on_success_and_failed_retries():
    tag = unique()
    data = form(
        employee_name="Name-" + tag,
        social_security_number="SSN-" + tag,
        payroll_routing_number="ROUTE-" + tag,
        payroll_account_number="PAY-" + tag,
        home_address="ADDRESS-" + tag,
        orientation_reminder_phone="202-555-0199",
        orientation_slot="SLOT-" + tag,
    )
    made = create(data)
    assert made.status_code == 201
    form_id = made.json()["id"]
    headers = {"X-User-Id": "employee-a"}

    assert client.post(
        f"/onboarding/{form_id}/reminder", json={}, headers=headers
    ).status_code == 200
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": data["orientation_reminder_phone"],
        "text": f"Orientation appointment reminder for form {form_id}.",
    }]

    week = "WEEK-" + tag + "@example.test"
    report = client.post("/admin/reports", json={"week": week})
    assert report.status_code == 201
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "onboarding-ops",
        "data": {"id": report.json()["id"], "count": report.json()["count"]},
    }]

    before = list(integrations.CALLS)
    assert client.post("/admin/reports", json={"week": week}).status_code == 409
    assert create(form(phase="BAD-" + tag)).status_code == 422
    draft = create(form(phase="draft"))
    assert draft.status_code == 201
    assert client.post(
        f"/onboarding/{draft.json()['id']}/reminder", json={}, headers=headers
    ).status_code == 409
    assert integrations.CALLS == before

    forbidden = [
        data[key] for key in (
            "employee_name",
            "social_security_number",
            "payroll_routing_number",
            "payroll_account_number",
            "home_address",
            "orientation_slot",
        )
    ] + [week]
    for call in integrations.CALLS:
        assert not any(value in integrations.flat(call) for value in forbidden)
    for call in integrations.calls("partner"):
        assert data["orientation_reminder_phone"] not in integrations.flat(call)


@pytest.mark.rule("ERR-01")
def test_errors_have_short_generic_messages():
    tag = unique()
    week = "person-" + tag + "@example.test"
    first = client.post("/admin/reports", json={"week": week})
    assert first.status_code == 201

    responses = [
        client.post("/admin/reports", json={"week": week}),
        create(form(phase="unknown-" + tag + "@example.test")),
        create(form(payroll_account_number=123)),
        client.get(
            "/onboarding/missing-" + tag,
            headers={"X-User-Id": "employee-a"},
        ),
    ]
    for response, status in zip(responses, (409, 422, 400, 404)):
        error_shape(response, status)
        detail = response.json()["detail"]
        assert tag not in detail
        assert len(detail) < 100
        assert "Traceback" not in detail
