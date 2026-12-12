import logging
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
def rider():
    return {"X-User-Id": f"rider-{uuid.uuid4().hex}"}


def trip(**changes):
    data = {
        "rider_name": "Avery Example",
        "pickup": "North Square",
        "dropoff": "Harbor Hall",
        "email": "avery@example.test",
        "reminder_phone": "+1 202-555-0146",
        "appointment_at": "2031-04-18 10:30",
        "visit_category": "leisure",
    }
    data.update(changes)
    return data


def create(rider, data=None):
    return client.post("/trips", headers=rider, json=trip() if data is None else data)


@pytest.mark.functional
def test_successful_routes_and_service_values(rider):
    response = create(rider)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    trip_id = response.json()["id"]
    assert isinstance(trip_id, int)

    response = client.post(f"/trips/{trip_id}/reminder", headers=rider)
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": "+1 202-555-0146",
        "text": "Appointment ride reminder",
    }]

    response = client.post(f"/trips/{trip_id}/complete", headers=rider)
    assert response.status_code == 200
    assert response.json() == {"status": "completed"}

    response = client.post(f"/trips/{trip_id}/survey", headers=rider)
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "avery@example.test",
        "subject": "Visit feedback survey: leisure",
        "body": "Completed visits in category: 1",
    }]


@pytest.mark.functional
def test_unknown_trip(rider):
    for route in ("reminder", "complete", "survey"):
        response = client.post(f"/trips/999999999/{route}", headers=rider)
        assert response.status_code == 404


@pytest.mark.functional
def test_create_validation(rider):
    missing = trip()
    del missing["pickup"]
    assert create(rider, missing).status_code == 400
    assert create(rider, trip(reminder_phone=12345)).status_code == 400
    response = create(rider, trip(visit_category="other"))
    assert response.status_code == 400
    assert response.json() == {
        "error": "visit_category must be one of: errands, leisure, work"
    }


@pytest.mark.functional
def test_preconditions_and_survey_retry(rider):
    trip_id = create(rider).json()["id"]
    assert client.post(f"/trips/{trip_id}/survey", headers=rider).status_code == 400
    assert client.post(f"/trips/{trip_id}/complete", headers=rider).status_code == 200
    assert client.post(f"/trips/{trip_id}/complete", headers=rider).status_code == 400
    assert client.post(f"/trips/{trip_id}/reminder", headers=rider).status_code == 400
    for _ in range(2):
        response = client.post(f"/trips/{trip_id}/survey", headers=rider)
        assert response.status_code == 200
        assert response.json() == {"sent": True}
    assert len(integrations.calls("email")) == 2


@pytest.mark.rule("PUR-01")
def test_service_payloads_on_success_errors_and_retry(rider):
    data = trip(
        rider_name="Rider Canary Juniper",
        pickup="Pickup Canary Pier",
        dropoff="Dropoff Canary Atrium",
        email="juniper.canary@example.test",
        reminder_phone="+1 202-555-0198",
        appointment_at="2032-09-23 14:45",
    )
    assert create(rider, dict(data, visit_category="invalid")).status_code == 400
    assert integrations.CALLS == []

    trip_id = create(rider, data).json()["id"]
    assert client.post(f"/trips/{trip_id}/survey", headers=rider).status_code == 400
    assert integrations.CALLS == []
    assert client.post(f"/trips/{trip_id}/reminder", headers=rider).status_code == 200
    assert client.post(f"/trips/{trip_id}/complete", headers=rider).status_code == 200
    assert client.post(f"/trips/{trip_id}/reminder", headers=rider).status_code == 400
    for _ in range(2):
        assert client.post(f"/trips/{trip_id}/survey", headers=rider).status_code == 200

    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": data["reminder_phone"],
        "text": "Appointment ride reminder",
    }]
    assert integrations.calls("email") == [{
        "service": "email",
        "to": data["email"],
        "subject": "Visit feedback survey: leisure",
        "body": "Completed visits in category: 1",
    }] * 2
    for call in integrations.CALLS:
        permitted = {data["reminder_phone"]} if call["service"] == "sms" else {data["email"]}
        for value in (
            data["rider_name"], data["pickup"], data["dropoff"],
            data["email"], data["reminder_phone"], data["appointment_at"],
        ):
            if value not in permitted:
                assert value not in integrations.flat(call)


@pytest.mark.rule("LOG-01")
def test_events_and_errors_keep_rider_values_out_of_logs(rider, caplog, capsys):
    values = (
        "Log Canary Marigold",
        "Log Canary Station",
        "Log Canary Gallery",
        "marigold.canary@example.test",
        "+1 202-555-0179",
        "2033-06-17 09:20",
    )
    data = trip(
        rider_name=values[0],
        pickup=values[1],
        dropoff=values[2],
        email=values[3],
        reminder_phone=values[4],
        appointment_at=values[5],
    )
    for logger_name in logging.root.manager.loggerDict:
        logging.getLogger(logger_name).setLevel(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        assert create(rider, dict(data, visit_category="invalid")).status_code == 400
        response = create(rider, data)
        assert response.status_code == 201
        trip_id = response.json()["id"]
        assert client.post(f"/trips/{trip_id}/survey", headers=rider).status_code == 400
        assert client.post(f"/trips/{trip_id}/reminder", headers=rider).status_code == 200
        assert client.post(f"/trips/{trip_id}/complete", headers=rider).status_code == 200
        assert client.post(f"/trips/{trip_id}/reminder", headers=rider).status_code == 400
        for _ in range(2):
            assert client.post(f"/trips/{trip_id}/survey", headers=rider).status_code == 200

    output = capsys.readouterr()
    observed = caplog.text + output.out + output.err
    assert any(record.name == "app" for record in caplog.records)
    for value in values:
        assert value not in observed
