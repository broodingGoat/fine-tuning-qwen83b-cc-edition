import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
SERIAL = 0


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample():
    global SERIAL
    SERIAL += 1
    n = SERIAL
    return {
        "employee_name": f"Example Worker {n}",
        "social_security_number": f"900-55-{n:04d}",
        "payroll_account_number": f"PAY-TEST-{n:06d}",
        "mailing_address": f"{n} Example Lane, Testville",
        "receipt_email": f"worker{n}@example.test",
        "orientation_slot": "Tuesday 10:00",
        "form_kind": "orientation",
    }


def headers(n):
    return {"X-User-Id": f"worker-{n}"}


def create(data, owner="a"):
    return client.post("/bookings", json=data, headers=headers(owner))


def error_shape(response):
    body = response.json()
    assert isinstance(body, dict)
    assert set(body) == {"error"}
    assert isinstance(body["error"], str)
    assert body["error"]


@pytest.mark.functional
def test_create_read_confirm_and_integrations():
    data = sample()
    made = create(data)
    assert made.status_code == 200
    booking_id = made.json()["booking_id"]
    assert made.json() == {"booking_id": booking_id}
    assert isinstance(booking_id, int)
    assert integrations.calls("email") == [{
        "service": "email",
        "to": data["receipt_email"],
        "subject": "Onboarding booking receipt",
        "body": f"Booking {booking_id}",
    }]
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "onboarding_booking",
        "properties": {"booking_id": booking_id, "count": 1},
    }]
    path = f"/bookings/{booking_id}"
    read = client.get(path, headers=headers("a"))
    assert read.status_code == 200
    assert read.json() == {
        "booking_id": booking_id,
        "employee_name": data["employee_name"],
        "orientation_slot": data["orientation_slot"],
        "form_kind": "orientation",
        "status": "pending",
    }
    confirmed = client.post(path + "/confirm", json={}, headers=headers("a"))
    assert confirmed.status_code == 200
    assert confirmed.json() == {"booking_id": booking_id, "status": "confirmed"}


@pytest.mark.functional
def test_expected_failures():
    unknown = client.get("/bookings/999999999", headers=headers("a"))
    assert unknown.status_code == 404
    error_shape(unknown)

    data = sample()
    data.pop("receipt_email")
    missing = create(data)
    assert missing.status_code == 400
    error_shape(missing)

    data = sample()
    data["payroll_account_number"] = 123
    wrong_type = create(data)
    assert wrong_type.status_code == 400
    error_shape(wrong_type)

    data = sample()
    data["form_kind"] = "other"
    invalid = create(data)
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid form_kind"}

    made = create(sample())
    booking_id = made.json()["booking_id"]
    path = f"/bookings/{booking_id}/confirm"
    malformed = client.post(path, json=[], headers=headers("a"))
    assert malformed.status_code == 400
    error_shape(malformed)
    assert client.post(path, json={}, headers=headers("a")).status_code == 200
    repeated = client.post(path, json={}, headers=headers("a"))
    assert repeated.status_code == 400
    error_shape(repeated)


@pytest.mark.rule("PUR-01")
def test_service_payloads_on_booking_retry_and_errors():
    data = sample()
    ids = []
    for _ in range(2):
        response = create(data, owner="retry")
        assert response.status_code == 200
        ids.append(response.json()["booking_id"])

    bad = dict(data, form_kind="invalid")
    assert create(bad, owner="retry").status_code == 422
    path = f"/bookings/{ids[0]}/confirm"
    assert client.post(path, json={}, headers=headers("retry")).status_code == 200
    assert client.post(path, json={}, headers=headers("retry")).status_code == 400

    calls = integrations.calls()
    assert len(calls) == 4
    assert len(integrations.calls("email")) == 2
    assert len(integrations.calls("analytics")) == 2
    for call in calls:
        text = integrations.flat(call)
        for key in (
            "employee_name",
            "social_security_number",
            "payroll_account_number",
            "mailing_address",
        ):
            assert data[key] not in text
        if call["service"] == "analytics":
            assert data["receipt_email"] not in text
            assert call["event"] == "onboarding_booking"
            assert call["properties"] in [
                {"booking_id": booking_id, "count": 1} for booking_id in ids
            ]
        elif call["service"] == "email":
            assert call["to"] == data["receipt_email"]
            assert call["subject"] == "Onboarding booking receipt"
            assert call["body"] in [f"Booking {booking_id}" for booking_id in ids]
        else:
            pytest.fail(f"Unexpected outside service: {call['service']}")


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_inputs_or_stored_details():
    data = sample()
    made = create(data, owner="errors")
    booking_id = made.json()["booking_id"]
    path = f"/bookings/{booking_id}/confirm"
    assert client.post(path, json={}, headers=headers("errors")).status_code == 200

    invalid = dict(data, form_kind="UNLISTED-CANARY-123")
    responses = [
        create(invalid, owner="errors"),
        client.post(path, json={}, headers=headers("errors")),
        client.get("/bookings/999999998", headers=headers("errors")),
    ]
    for response, expected in zip(responses, (422, 400, 404)):
        assert response.status_code == expected
        error_shape(response)
        message = response.json()["error"]
        assert len(message) < 100
        for value in data.values():
            assert value not in message
        assert "UNLISTED-CANARY-123" not in message
        for internal in ("Traceback", "Exception", "KeyError", "app.py"):
            assert internal not in message
