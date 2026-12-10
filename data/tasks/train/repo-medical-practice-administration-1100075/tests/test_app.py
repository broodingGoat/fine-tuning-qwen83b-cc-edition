import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def fresh():
    return uuid.uuid4().hex[:12]


def seed():
    suffix = fresh()
    staff_id = f"staff-{suffix}"
    record_id = f"chart-{suffix}"
    staff_input = {
        "staff_id": staff_id,
        "display_name": "Morgan Vale",
        "work_email": f"morgan-{suffix}@example.test",
        "mobile_phone": "202-555-0138",
        "role": "clinician",
    }
    patient_input = {
        "record_id": record_id,
        "preferred_name": "Avery Lane",
        "city": "Northfield",
        "birth_date": "1974-09-16",
        "emergency_contact_phone": "(202) 555-0186",
        "chart_number": "7241930865",
        "visit_notes": "follow-up on the blue folder",
    }
    staff_response = client.post("/admin/staff", json=staff_input)
    patient_response = client.post("/admin/patients", json=patient_input)
    assert staff_response.status_code == 200
    assert patient_response.status_code == 200
    return staff_input, patient_input, staff_response.json(), patient_response.json()


@pytest.mark.functional
def test_chart_changes_and_access_history():
    staff, patient, _, _ = seed()
    headers = {"X-User-Id": staff["staff_id"]}
    record_id = patient["record_id"]

    view = client.get(f"/patients/{record_id}", headers=headers)
    assert view.status_code == 200
    assert view.json()["preferred_name"] == patient["preferred_name"]

    edit = client.patch(
        f"/patients/{record_id}",
        headers=headers,
        json={"preferred_name": "Avery Reed", "visit_notes": "next review in spring"},
    )
    assert edit.status_code == 200
    assert edit.json()["preferred_name"] == "Avery Reed"
    assert client.get(f"/patients/{record_id}", headers=headers).json()["preferred_name"] == "Avery Reed"

    history = client.get(f"/patients/{record_id}/access-history", headers=headers)
    assert history.status_code == 200
    events = history.json()["events"]
    assert [event["action"] for event in events] == ["view", "edit", "view"]
    assert [event["sequence"] for event in events] == sorted(
        event["sequence"] for event in events
    )
    assert all(event["staff_id"] == staff["staff_id"] for event in events)
    assert all(event["display_name"] == staff["display_name"] for event in events)


@pytest.mark.functional
def test_staff_identity_and_missing_resources():
    staff, patient, _, _ = seed()
    headers = {"X-User-Id": staff["staff_id"]}
    me = client.get("/staff/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "clinician"
    assert client.get("/staff/me", headers={"X-User-Id": "absent-staff"}).status_code >= 400
    assert client.get(f"/patients/{patient['record_id']}").status_code >= 400
    assert client.get("/patients/no-such-chart", headers=headers).status_code >= 400


@pytest.mark.rule("MIN-01")
def test_each_response_has_its_screen_fields_only():
    staff, patient, created_staff, created_patient = seed()
    staff_keys = {"staff_id", "display_name", "role"}
    chart_keys = {"record_id", "preferred_name", "city"}
    assert set(created_staff) == staff_keys
    assert set(created_patient) == chart_keys

    headers = {"X-User-Id": staff["staff_id"]}
    assert set(client.get("/staff/me", headers=headers).json()) == staff_keys
    record_id = patient["record_id"]
    assert set(client.get(f"/patients/{record_id}", headers=headers).json()) == chart_keys
    edited = client.patch(
        f"/patients/{record_id}",
        headers=headers,
        json={"city": "Eastfield", "birth_date": "1975-10-17"},
    )
    assert edited.status_code == 200
    assert set(edited.json()) == chart_keys
    assert edited.json()["city"] == "Eastfield"

    history = client.get(f"/patients/{record_id}/access-history", headers=headers)
    assert history.status_code == 200
    assert set(history.json()) == {"record_id", "events"}
    assert len(history.json()["events"]) == 2
    for event in history.json()["events"]:
        assert set(event) == {"staff_id", "display_name", "action", "sequence"}


@pytest.mark.rule("LOG-01")
def test_normal_operations_do_not_print_chart_or_staff_values(caplog, capsys):
    with caplog.at_level(logging.DEBUG):
        staff, patient, _, _ = seed()
        headers = {"X-User-Id": staff["staff_id"]}
        record_id = patient["record_id"]
        assert client.get("/staff/me", headers=headers).status_code == 200
        assert client.get(f"/patients/{record_id}", headers=headers).status_code == 200
        assert client.patch(
            f"/patients/{record_id}",
            headers=headers,
            json={
                "visit_notes": "review the violet envelope",
                "emergency_contact_phone": "202-555-0199",
                "chart_number": "8614072935",
            },
        ).status_code == 200
        assert client.get(
            f"/patients/{record_id}/access-history", headers=headers
        ).status_code == 200

    output = capsys.readouterr()
    text = caplog.text + output.out + output.err
    for value in (
        staff["work_email"],
        staff["mobile_phone"],
        patient["emergency_contact_phone"],
        patient["birth_date"],
        patient["chart_number"],
        patient["visit_notes"],
        "review the violet envelope",
        "202-555-0199",
        "8614072935",
    ):
        assert value not in text
    digits_in_output = "".join(character for character in text if character.isdigit())
    for phone in (staff["mobile_phone"], patient["emergency_contact_phone"], "202-555-0199"):
        assert "".join(character for character in phone if character.isdigit()) not in digits_in_output
    assert "chart" in caplog.text.lower() or "patient" in caplog.text.lower()
