import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def seed():
    def create():
        suffix = uuid.uuid4().hex[:12]
        patient = {
            "patient_key": f"pt-{suffix}",
            "full_name": f"Marina Example {suffix}",
            "birth_date": "1987-06-23",
            "medical_record_number": f"MRN-{uuid.uuid4().hex[:16]}",
            "mobile_phone": "+1-202-555-0146",
            "emergency_contact_phone": "+1-202-555-0198",
        }
        visit = {
            "appointment_key": f"visit-{suffix}",
            "patient_key": patient["patient_key"],
            "starts_at": "2032-04-18T09:30:00",
            "clinic_name": "North Quay Clinic",
            "reason": f"follow-up for condition-{suffix}",
            "clinician_notes": f"Clinical note marker-{suffix}: review symptoms",
        }
        assert client.post("/admin/patients", json=patient).status_code == 200
        assert client.post("/admin/appointments", json=visit).status_code == 200
        return patient, visit

    return create


def headers(patient):
    return {"X-User-Id": patient["patient_key"]}


@pytest.mark.functional
def test_staff_create_and_patient_views(seed):
    patient, visit = seed()
    assert client.get("/appointments", headers=headers(patient)).json() == [{
        "appointment_key": visit["appointment_key"],
        "starts_at": visit["starts_at"],
        "clinic_name": visit["clinic_name"],
    }]
    assert client.get(
        f"/appointments/{visit['appointment_key']}", headers=headers(patient)
    ).json() == {
        "appointment_key": visit["appointment_key"],
        "starts_at": visit["starts_at"],
        "clinic_name": visit["clinic_name"],
        "reason": visit["reason"],
    }


@pytest.mark.functional
def test_patient_visits_are_separate(seed):
    first, first_visit = seed()
    second, second_visit = seed()
    listed = client.get("/appointments", headers=headers(second)).json()
    assert second_visit["appointment_key"] in [v["appointment_key"] for v in listed]
    assert first_visit["appointment_key"] not in [v["appointment_key"] for v in listed]
    assert client.get(
        f"/appointments/{first_visit['appointment_key']}", headers=headers(second)
    ).status_code in (403, 404)
    assert client.post(
        f"/appointments/{first_visit['appointment_key']}/reminder",
        headers=headers(second),
    ).status_code in (403, 404)
    assert integrations.calls("sms") == []


@pytest.mark.functional
def test_own_reminder_is_sent(seed):
    patient, visit = seed()
    response = client.post(
        f"/appointments/{visit['appointment_key']}/reminder",
        headers=headers(patient),
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("MIN-01")
def test_creation_and_visit_responses_have_the_requested_fields(seed):
    suffix = uuid.uuid4().hex[:12]
    patient = {
        "patient_key": f"pt-{suffix}",
        "full_name": "Alex Example",
        "birth_date": "1976-08-12",
        "medical_record_number": f"MRN-{uuid.uuid4().hex[:16]}",
        "mobile_phone": "+1-202-555-0113",
        "emergency_contact_phone": "+1-202-555-0172",
    }
    created = client.post("/admin/patients", json=patient)
    assert created.status_code == 200
    assert created.json() == {"patient_key": patient["patient_key"]}

    visit = {
        "appointment_key": f"visit-{suffix}",
        "patient_key": patient["patient_key"],
        "starts_at": "2032-06-03T14:00:00",
        "clinic_name": "North Quay Clinic",
        "reason": "review",
        "clinician_notes": "Follow-up examination",
    }
    created_visit = client.post("/admin/appointments", json=visit)
    assert created_visit.status_code == 200
    assert created_visit.json() == {"appointment_key": visit["appointment_key"]}

    listed = client.get("/appointments", headers=headers(patient)).json()
    item = next(v for v in listed if v["appointment_key"] == visit["appointment_key"])
    assert set(item) == {"appointment_key", "starts_at", "clinic_name"}
    detail = client.get(
        f"/appointments/{visit['appointment_key']}", headers=headers(patient)
    ).json()
    assert set(detail) == {"appointment_key", "starts_at", "clinic_name", "reason"}


@pytest.mark.rule("PUR-01")
def test_reminder_services_receive_their_appointment_inputs(seed):
    patient, visit = seed()
    response = client.post(
        f"/appointments/{visit['appointment_key']}/reminder",
        headers=headers(patient),
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}

    sms = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert len(sms) == len(analytics) == 1
    assert sms[0]["phone"] == patient["mobile_phone"]
    assert visit["starts_at"] in sms[0]["text"]
    assert visit["clinic_name"] in sms[0]["text"]
    assert analytics[0]["event"] == "appointment_reminder"
    assert analytics[0]["properties"] == {"appointment_key": visit["appointment_key"]}

    service_content = repr(analytics[0]) + sms[0]["text"]
    for value in (
        patient["full_name"],
        patient["birth_date"],
        patient["medical_record_number"],
        patient["emergency_contact_phone"],
        visit["reason"],
        visit["clinician_notes"],
    ):
        assert value not in service_content
    assert patient["mobile_phone"] not in repr(analytics[0])


@pytest.mark.rule("LOG-01")
def test_normal_activity_logs_events_without_patient_values(seed, caplog, capsys):
    loggers = [logging.getLogger()] + [
        obj for obj in logging.Logger.manager.loggerDict.values()
        if isinstance(obj, logging.Logger)
    ]
    levels = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            patient, visit = seed()
            assert client.get("/appointments", headers=headers(patient)).status_code == 200
            assert client.get(
                f"/appointments/{visit['appointment_key']}", headers=headers(patient)
            ).status_code == 200
            assert client.post(
                f"/appointments/{visit['appointment_key']}/reminder",
                headers=headers(patient),
            ).status_code == 200
    finally:
        for logger, level in levels:
            logger.setLevel(level)

    captured = capsys.readouterr()
    output = "\n".join(record.getMessage() for record in caplog.records)
    output += captured.out + captured.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (
        patient["full_name"],
        patient["birth_date"],
        patient["medical_record_number"],
        patient["mobile_phone"],
        patient["emergency_contact_phone"],
        visit["reason"],
        visit["clinician_notes"],
    ):
        assert value not in output
    digits = re.sub(r"\D", "", output)
    for phone in (patient["mobile_phone"], patient["emergency_contact_phone"]):
        assert re.sub(r"\D", "", phone) not in digits
