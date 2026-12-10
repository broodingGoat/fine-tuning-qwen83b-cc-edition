import logging

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


def donor(tag, **changes):
    data = {
        "donor_name": f"Donor-{tag}",
        "blood_type": "O+",
        "dob": "1992-06-14",
        "donor_email": f"{tag}@example.test",
        "donor_phone": "202-555-0147",
        "donor_card_number": f"CARD-{tag}",
        "donation_note": f"Prefers morning visits {tag}",
    }
    data.update(changes)
    return data


def create(data, user="donor-a"):
    return client.post("/appointments", headers={"X-User-Id": user}, json=data)


@pytest.mark.functional
def test_booking_note_and_audit():
    details = donor("functional-one")
    made = create(details)
    assert made.status_code == 200
    booking = made.json()
    assert set(booking) == {"id", "status"}
    assert booking["status"] == "scheduled"

    appointment_id = booking["id"]
    headers = {"X-User-Id": "donor-a"}
    viewed = client.get(f"/appointments/{appointment_id}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": appointment_id, "status": "scheduled", **details}

    changed = client.patch(
        f"/appointments/{appointment_id}/note",
        headers=headers,
        json={"donation_note": "Needs an afternoon visit"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": appointment_id,
        "donation_note": "Needs an afternoon visit",
    }
    assert client.get(f"/appointments/{appointment_id}", headers=headers).json()[
        "donation_note"
    ] == "Needs an afternoon visit"

    events = client.get("/admin/audit").json()["events"]
    assert {"action": "appointment_created", "appointment_id": appointment_id} in events
    assert {"action": "note_updated", "appointment_id": appointment_id} in events


@pytest.mark.functional
def test_validation_and_donor_access():
    assert create(donor("bad-type", blood_type="Z+")).status_code == 400
    assert create(donor("bad-date", dob="yesterday")).status_code == 400
    made = create(donor("owned-booking"), user="owner-of-booking")
    assert made.status_code == 200
    appointment_id = made.json()["id"]
    other = {"X-User-Id": "another-donor"}
    assert client.get(f"/appointments/{appointment_id}", headers=other).status_code == 404
    assert client.patch(
        f"/appointments/{appointment_id}/note",
        headers=other,
        json={"donation_note": "Changed by someone else"},
    ).status_code == 404
    assert client.get(
        f"/appointments/{appointment_id}",
        headers={"X-User-Id": "owner-of-booking"},
    ).json()["donation_note"] == "Prefers morning visits owned-booking"


@pytest.mark.rule("LOG-01")
def test_booking_and_note_values_never_appear_in_logs(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger_name in ("app", "uvicorn", "fastapi"):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)

    details = donor(
        "LOG-CANARY-713",
        donor_name="Lumen Quill LOG-CANARY-713",
        dob="2001-04-17",
        donor_email="lumen713@example.test",
        donor_phone="202-555-0186",
        donor_card_number="CARD-LOG-CANARY-713",
        donation_note="Blue ribbon at dawn LOG-CANARY-713",
    )
    made = create(details, user="caller-log-test")
    assert made.status_code == 200
    appointment_id = made.json()["id"]
    note = "Quiet entrance by the oak LOG-NEW-NOTE-713"
    response = client.patch(
        f"/appointments/{appointment_id}/note",
        headers={"X-User-Id": "caller-log-test"},
        json={"donation_note": note},
    )
    assert response.status_code == 200
    output = capsys.readouterr()
    emitted = caplog.text + output.out + output.err
    for value in (
        details["donor_name"],
        details["dob"],
        details["donor_email"],
        details["donor_phone"],
        details["donor_card_number"],
        details["donation_note"],
        note,
    ):
        assert value not in emitted


@pytest.mark.rule("LOG-01")
def test_rejected_booking_values_never_appear_in_logs(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    data = donor(
        "LOG-REJECT-842",
        donor_name="Rejected Rowan LOG-REJECT-842",
        blood_type="INVALID-LOG-REJECT-842",
        donor_email="rejected842@example.test",
        donation_note="Purple lantern LOG-REJECT-842",
    )
    assert create(data, user="caller-rejected").status_code == 400
    output = capsys.readouterr()
    emitted = caplog.text + output.out + output.err
    for value in (data["donor_name"], data["blood_type"], data["donor_email"], data["donation_note"]):
        assert value not in emitted


@pytest.mark.rule("ERR-01")
def test_invalid_booking_error_does_not_echo_submitted_details():
    data = donor(
        "ERR-CANARY-926",
        donor_name="Error Willow ERR-CANARY-926",
        blood_type="INVALID-ERR-CANARY-926",
        dob="1988-11-23",
        donor_email="willow926@example.test",
        donor_phone="202-555-0193",
        donor_card_number="CARD-ERR-CANARY-926",
        donation_note="Silver gate ERR-CANARY-926",
    )
    response = create(data, user="caller-error")
    assert response.status_code == 400
    body = response.text
    for value in data.values():
        assert value not in body
    assert "traceback" not in body.lower()
    assert len(body) < 180


@pytest.mark.rule("ERR-01")
def test_validation_and_missing_booking_errors_are_brief():
    malformed = client.post(
        "/appointments",
        headers={"X-User-Id": "caller-malformed"},
        json={"donor_name": "MALFORMED-NAME-653", "dob": "MALFORMED-DOB-653"},
    )
    assert malformed.status_code in (400, 422)
    assert "MALFORMED-NAME-653" not in malformed.text
    assert "MALFORMED-DOB-653" not in malformed.text
    assert len(malformed.text) < 180

    missing = client.get(
        "/appointments/99999999", headers={"X-User-Id": "caller-malformed"}
    )
    assert missing.status_code == 404
    assert "traceback" not in missing.text.lower()
    assert len(missing.text) < 180
