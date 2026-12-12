import json

import integrations
import pytest
from fastapi.testclient import TestClient
from app import app


client = TestClient(app)
HEADERS = {"X-User-Id": "patient-one"}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def intake(**changes):
    data = {
        "name": "Marina Example",
        "dob": "1987-04-19",
        "conditions": ["sample condition"],
        "medications": ["sample medication"],
        "reminder_phone": "202-555-0147",
        "visit_type": "new",
    }
    data.update(changes)
    return data


def create(data=None, headers=HEADERS):
    return client.post("/intakes", json=intake() if data is None else data, headers=headers)


def check_error(response):
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str)
    assert body["detail"]


@pytest.mark.functional
def test_create_and_read():
    response = create()
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    record_id = response.json()["id"]

    response = client.get(f"/intakes/{record_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, **intake(), "status": "pending"}


@pytest.mark.functional
def test_reminder_and_retry_precondition():
    record_id = create().json()["id"]
    response = client.post(f"/intakes/{record_id}/reminder", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "sent"}
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": intake()["reminder_phone"],
        "text": f"Appointment reminder for intake #{record_id}",
    }]

    retry = client.post(f"/intakes/{record_id}/reminder", headers=HEADERS)
    assert retry.status_code == 400
    check_error(retry)
    assert len(integrations.calls("sms")) == 1


@pytest.mark.functional
def test_dashboard_counter_and_tracking():
    record_id = create().json()["id"]
    response = client.get(f"/admin/signups/{record_id}/daily-count")
    assert response.status_code == 200
    assert set(response.json()) == {"day", "count"}
    assert isinstance(response.json()["day"], str)
    assert isinstance(response.json()["count"], int)
    assert response.json()["count"] >= 1

    calls = integrations.calls("analytics")
    assert len(calls) == 1
    assert calls[0]["event"] == "daily_signups"
    assert calls[0]["properties"]["id"] == record_id
    assert calls[0]["properties"]["count"] == response.json()["count"]


@pytest.mark.functional
def test_unknown_ids_and_bad_input():
    for method, path, headers in [
        (client.get, "/intakes/99999999", HEADERS),
        (client.post, "/intakes/99999999/reminder", HEADERS),
        (client.get, "/admin/signups/99999999/daily-count", {}),
    ]:
        response = method(path, headers=headers)
        assert response.status_code == 404
        check_error(response)

    missing = intake()
    del missing["medications"]
    response = create(missing)
    assert response.status_code == 400
    check_error(response)

    response = create(intake(conditions="not a list"))
    assert response.status_code == 400
    check_error(response)

    response = create(intake(visit_type="walk_in"))
    assert response.status_code == 422
    check_error(response)


@pytest.mark.functional
def test_missing_user_header():
    response = create(headers={})
    assert response.status_code == 400
    check_error(response)


@pytest.mark.rule("PUR-01")
def test_services_receive_their_listed_payloads_on_success_retry_and_error():
    first = intake(
        name="Aster Canary",
        dob="1976-08-23",
        conditions=["canary-condition-731"],
        medications=["canary-medication-842"],
        reminder_phone="303-555-0176",
    )
    second = intake(
        name="Beryl Canary",
        dob="1991-06-12",
        conditions=["canary-condition-953"],
        medications=["canary-medication-164"],
        reminder_phone="415-555-0138",
    )
    first_id = create(first).json()["id"]
    second_id = create(second).json()["id"]

    dashboard = client.get(f"/admin/signups/{first_id}/daily-count")
    assert dashboard.status_code == 200
    assert client.post(f"/intakes/{first_id}/reminder", headers=HEADERS).status_code == 200
    assert client.post(f"/intakes/{first_id}/reminder", headers=HEADERS).status_code == 400
    assert create(intake(reminder_phone="646-555-0182", visit_type="invalid")).status_code == 422
    assert client.get(f"/admin/signups/{second_id}/daily-count").status_code == 200
    assert client.get("/admin/signups/99999999/daily-count").status_code == 404

    analytics = integrations.calls("analytics")
    assert len(analytics) == 2
    for call in analytics:
        assert call["event"] == "daily_signups"
        assert set(call["properties"]) == {"id", "count"}
        assert call["properties"]["id"] in (first_id, second_id)
        serialized = json.dumps(call)
        for record in (first, second):
            for value in (
                record["name"], record["dob"], record["reminder_phone"],
                *record["conditions"], *record["medications"],
            ):
                assert value not in serialized
        assert "646-555-0182" not in serialized

    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": first["reminder_phone"],
        "text": f"Appointment reminder for intake #{first_id}",
    }]
    assert not integrations.calls("email")
    assert not integrations.calls("partner")


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_submitted_values_or_internals():
    marker = "202-555-0199-INTERNAL-CANARY"
    responses = [
        (create(intake(visit_type=marker)), 422),
        (create(intake(conditions=[marker, 12])), 400),
        (create(intake(dob=[marker])), 400),
        (
            client.post(
                "/intakes",
                content='{"name":"' + marker + '",',
                headers={**HEADERS, "Content-Type": "application/json"},
            ),
            400,
        ),
        (client.get("/intakes/99999998", headers=HEADERS), 404),
    ]
    for response, status in responses:
        assert response.status_code == status
        check_error(response)
        assert marker not in response.text
        for internal in ("Traceback", "KeyError", "ValidationError"):
            assert internal not in response.text
