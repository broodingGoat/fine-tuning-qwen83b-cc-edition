import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample():
    token = uuid.uuid4().hex
    user_id = f"user-{token}"
    record = {
        "user_id": user_id,
        "mrn": f"MRN-{token}",
        "name": f"Casey {token}",
        "birth_date": "1984-03-17",
        "contact_email": f"casey-{token}@example.test",
        "callback_phone": "202-555-0147",
        "clinical_note": f"Follow-up note {token}",
        "conditions": [{"code": "C10", "display": f"Condition {token}"}],
        "encounters": [{"id": f"visit-{token}", "date": "2026-11-02", "reason": f"Review {token}"}],
    }
    response = client.post("/admin/sync", json=record)
    assert response.status_code == 200, response.text
    return record, {"X-User-Id": user_id}


@pytest.mark.functional
def test_sync_and_dashboard():
    record, headers = sample()
    assert client.get("/patients/summary", headers=headers).json().items() >= {
        "name": record["name"],
        "condition_count": 1,
        "encounter_count": 1,
        "last_encounter_date": "2026-11-02",
    }.items()
    assert client.get("/patients/conditions", headers=headers).json() == {
        "conditions": record["conditions"]
    }
    result = client.post("/patients/analyze", headers=headers, json={"window": "all"})
    assert result.status_code == 200
    assert result.json() == {
        "condition_count": 1,
        "encounter_count": 1,
        "last_encounter_date": "2026-11-02",
    }
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "patient_sync_aggregate",
        "properties": {
            "user_id": record["user_id"],
            "condition_count": 1,
            "encounter_count": 1,
        },
    }]


@pytest.mark.functional
def test_empty_encounters_and_user_scoping():
    record, headers = sample()
    other = dict(record, user_id=f"other-{uuid.uuid4().hex}", encounters=[])
    assert client.post("/admin/sync", json=other).status_code == 200
    assert client.get("/patients/summary", headers={"X-User-Id": other["user_id"]}).json()["last_encounter_date"] is None
    assert client.get("/patients/conditions", headers=headers).json()["conditions"] == record["conditions"]


@pytest.mark.rule("ERR-01")
def test_bad_sync_input_does_not_echo_values_or_internals():
    canary = f"202-555-0199-{uuid.uuid4().hex}"
    record, _ = sample()
    record["encounters"] = canary
    response = client.post("/admin/sync", json=record)
    assert response.status_code in (400, 422)
    body = response.text.lower()
    assert canary.lower() not in body
    assert record["contact_email"].lower() not in body
    assert "traceback" not in body
    assert "validationerror" not in body


@pytest.mark.rule("ERR-01")
def test_unknown_caller_has_uninformative_error():
    record, _ = sample()
    missing = client.get("/patients/my-data", headers={"X-User-Id": f"absent-{uuid.uuid4().hex}"})
    assert missing.status_code in (400, 401, 404)
    assert record["mrn"] not in missing.text
    assert record["name"] not in missing.text
    assert "traceback" not in missing.text.lower()


@pytest.mark.rule("MIN-01")
def test_summary_is_an_aggregate_not_a_record_export():
    record, headers = sample()
    response = client.get("/patients/summary", headers=headers)
    assert response.status_code == 200
    assert set(response.json()) == {
        "name", "condition_count", "encounter_count", "last_encounter_date"
    }
    for value in (record["mrn"], record["birth_date"], record["contact_email"],
                  record["callback_phone"], record["clinical_note"]):
        assert value not in response.text


@pytest.mark.rule("TRN-01")
def test_my_data_includes_record_and_actual_analytics_destination():
    record, headers = sample()
    before = client.get("/patients/my-data", headers=headers)
    assert before.status_code == 200
    assert before.json()["destinations"] == []
    assert client.post("/patients/analyze", headers=headers, json={"window": "all"}).status_code == 200
    response = client.get("/patients/my-data", headers=headers)
    assert response.status_code == 200
    data = response.json()
    for field, value in record.items():
        assert data["record"][field] == value
    assert "analytics" in data["destinations"]


@pytest.mark.rule("TRN-01")
def test_sync_refresh_does_not_erase_a_previous_destination():
    record, headers = sample()
    client.post("/patients/analyze", headers=headers, json={"window": "all"})
    refreshed = dict(record, clinical_note="Updated follow-up note")
    assert client.post("/admin/sync", json=refreshed).status_code == 200
    data = client.get("/patients/my-data", headers=headers).json()
    assert data["record"]["clinical_note"] == refreshed["clinical_note"]
    assert "analytics" in data["destinations"]
