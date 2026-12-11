import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def donor(user, **changes):
    body = {
        "name": "Example Donor",
        "blood_type": "O+",
        "dob": "1992-05-16",
        "reminder_phone": "202-555-0148",
    }
    body.update(changes)
    return client.post("/donors", json=body, headers={"X-User-Id": user})


def booking(user, donor_id, **changes):
    body = {"donor_id": donor_id, "session_date": "2030-01-05", "site": "North Hall"}
    body.update(changes)
    return client.post("/appointments", json=body, headers={"X-User-Id": user})


@pytest.mark.functional
def test_routes_and_retention():
    user = "functional-62"
    created = donor(user)
    assert created.status_code == 201
    donor_id = created.json()["id"]
    detail = client.get(f"/donors/{donor_id}", headers={"X-User-Id": user})
    assert detail.status_code == 200
    assert detail.json() == {
        "id": donor_id,
        "name": "Example Donor",
        "blood_type": "O+",
        "dob": "1992-05-16",
        "reminder_phone": "202-555-0148",
    }

    created_booking = booking(user, donor_id)
    assert created_booking.status_code == 201
    appointment_id = created_booking.json()["id"]
    detail = client.get(
        f"/appointments/{appointment_id}", headers={"X-User-Id": user}
    )
    assert detail.status_code == 200
    assert detail.json() == {
        "id": appointment_id,
        "donor_id": donor_id,
        "session_date": "2030-01-05",
        "site": "North Hall",
    }
    assert any(
        call["phone"] == "202-555-0148"
        and "2030-01-05" in call["text"]
        and "North Hall" in call["text"]
        for call in integrations.calls("sms")
    )

    report = client.get("/me/data", headers={"X-User-Id": user})
    assert report.status_code == 200
    assert set(report.json()) == {"donors", "appointments", "deliveries"}
    assert all(isinstance(report.json()[key], list) for key in report.json())

    run = client.post("/admin/retention/run", json={"today": "2030-04-01"})
    assert run.status_code == 200
    assert run.json()["today"] == "2030-04-01"
    assert run.json()["removed_appointments"] >= 1
    assert client.get(
        f"/appointments/{appointment_id}", headers={"X-User-Id": user}
    ).status_code == 404
    assert client.post(
        "/admin/retention/run", json={"today": "2030-04-01"}
    ).status_code == 409


@pytest.mark.functional
def test_validation_and_unknown_ids():
    user = "validation-62"
    assert client.get(
        "/donors/99999999", headers={"X-User-Id": user}
    ).status_code == 404
    assert client.get(
        "/appointments/99999999", headers={"X-User-Id": user}
    ).status_code == 404
    assert donor(user, name=None).status_code == 422
    assert donor(user, blood_type="other").status_code == 400
    donor_id = donor(user).json()["id"]
    assert booking(user, 99999999).status_code == 404
    assert booking(user, donor_id, site=12).status_code == 422
    assert client.post(
        "/admin/retention/run", json={"today": 20300401}
    ).status_code == 422


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_submitted_values_or_internals():
    user = "errors-62"
    canary = "1999-08-07-canary@example.test"
    response = donor(user, dob=canary)
    assert response.status_code == 422
    assert canary not in response.text
    assert "Traceback" not in response.text
    assert "Exception" not in response.text

    response = client.get("/donors/876543219876", headers={"X-User-Id": user})
    assert response.status_code == 404
    assert "876543219876" not in response.text


@pytest.mark.rule("TRN-01")
def test_data_report_includes_bookings_and_actual_dispatches():
    user = "report-62"
    created = donor(
        user,
        name="Casey Example",
        blood_type="AB-",
        dob="1987-11-23",
        reminder_phone="202-555-0196",
    )
    assert created.status_code == 201
    donor_id = created.json()["id"]
    created_booking = booking(
        user, donor_id, session_date="2031-06-20", site="East Pavilion"
    )
    assert created_booking.status_code == 201
    appointment_id = created_booking.json()["id"]
    assert integrations.calls("sms")

    response = client.get("/me/data", headers={"X-User-Id": user})
    assert response.status_code == 200
    data = response.json()
    assert {
        "id": donor_id,
        "user_id": user,
        "name": "Casey Example",
        "blood_type": "AB-",
        "dob": "1987-11-23",
        "reminder_phone": "202-555-0196",
    } in data["donors"]
    assert {
        "id": appointment_id,
        "donor_id": donor_id,
        "session_date": "2031-06-20",
        "site": "East Pavilion",
    } in data["appointments"]
    assert {
        "service": "sms",
        "appointment_id": appointment_id,
    } in data["deliveries"]
