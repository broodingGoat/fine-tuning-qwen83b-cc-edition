import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def payload(patient_id="patient-555-0101", **changes):
    data = {
        "patient_id": patient_id,
        "test_name": "Basic metabolic panel",
        "result_value": "Within reference range",
        "ordering_physician": "Dr. Example",
        "specimen_site": "Left arm",
        "collection_date": "2026-12-01",
        "clinical_note": "Routine follow-up",
        "callback_phone": "202-555-0101",
        "status": "final",
    }
    data.update(changes)
    return data


def create(client, data):
    response = client.post("/admin/results", json=data)
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"result_id", "status"}
    assert response.json()["status"] == data["status"]
    return response.json()["result_id"]


@pytest.mark.functional
def test_create_and_read_result(client):
    data = payload()
    result_id = create(client, data)
    response = client.get(
        f"/results/{result_id}", headers={"X-User-Id": data["patient_id"]}
    )
    assert response.status_code == 200
    assert response.json() == {"result_id": result_id, **data}


@pytest.mark.functional
def test_missing_result_and_invalid_submission(client):
    missing = client.get(
        f"/results/{uuid.uuid4().hex}", headers={"X-User-Id": "patient-555-0101"}
    )
    assert missing.status_code == 404
    invalid = client.post("/admin/results", json=payload(status="not-a-status"))
    assert invalid.status_code == 422


@pytest.mark.functional
def test_successful_opening_records_an_event(client):
    result_id = create(client, payload())
    response = client.get(
        f"/results/{result_id}", headers={"X-User-Id": "patient-555-0101"}
    )
    assert response.status_code == 200
    assert any(
        call["event"] == "result_opened"
        for call in integrations.calls("analytics")
    )


@pytest.mark.rule("ACC-01")
def test_result_ids_do_not_grant_access_to_other_patients(client):
    first = payload(patient_id="patient-555-0111", clinical_note="FIRST-NOTE-731")
    second = payload(patient_id="patient-555-0222", clinical_note="SECOND-NOTE-842")
    first_id = create(client, first)
    second_id = create(client, second)

    own = client.get(
        f"/results/{first_id}", headers={"X-User-Id": first["patient_id"]}
    )
    assert own.status_code == 200

    integrations.CALLS.clear()
    чужой = client.get(
        f"/results/{second_id}", headers={"X-User-Id": first["patient_id"]}
    )
    assert чужой.status_code in (403, 404)
    assert "SECOND-NOTE-842" not in чужой.text
    assert not integrations.calls("analytics")


@pytest.mark.rule("PUR-01")
def test_analytics_receives_opening_identifier_not_result_details(client):
    data = payload(
        patient_id="patient-555-0937",
        result_value="RESULT-CANARY-648",
        ordering_physician="PHYSICIAN-CANARY-527",
        specimen_site="SITE-CANARY-416",
        clinical_note="NOTE-CANARY-305",
        callback_phone="202-555-0198",
    )
    result_id = create(client, data)
    integrations.CALLS.clear()

    response = client.get(
        f"/results/{result_id}", headers={"X-User-Id": data["patient_id"]}
    )
    assert response.status_code == 200
    events = integrations.calls("analytics")
    assert len(events) == 1
    assert events[0]["event"] == "result_opened"
    assert events[0]["properties"] == {"result_id": result_id}


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_submitted_values_or_identifiers(client):
    bad_status = "STATUS-CANARY-84729"
    invalid = client.post("/admin/results", json=payload(status=bad_status))
    assert invalid.status_code == 422
    assert bad_status not in invalid.text
    assert "Traceback" not in invalid.text

    unknown_id = "UNKNOWN-RESULT-CANARY-69285"
    missing = client.get(
        f"/results/{unknown_id}", headers={"X-User-Id": "patient-555-0101"}
    )
    assert missing.status_code == 404
    assert unknown_id not in missing.text
    assert "Traceback" not in missing.text
