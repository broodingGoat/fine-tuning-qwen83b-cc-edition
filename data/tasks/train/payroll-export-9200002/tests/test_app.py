import csv
import io
import json
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def payload(**changes):
    data = {
        "employee_id": "EMP-CANARY-613",
        "salary": 84001.13,
        "tax_id": "TAX-CANARY-9082",
        "reminder_phone": "202-555-0142",
        "signup_date": "2027-01-05",
        "appointment_date": "2027-03-19",
        "status": "confirmed",
    }
    data.update(changes)
    return data


def create(client, **changes):
    return client.post(
        "/enrollments",
        headers={"X-User-Id": "payroll-user-a"},
        json=payload(**changes),
    )


def remind(client, record_id, user="payroll-user-a"):
    return client.post(
        f"/enrollments/{record_id}/remind",
        headers={"X-User-Id": user},
        json={},
    )


def error_shape(response):
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]


@pytest.mark.functional
def test_all_routes_and_service_jobs(client):
    result = create(client)
    assert result.status_code == 201
    record_id = result.json()["id"]
    assert isinstance(record_id, int)

    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "dashboard@example.test"
    assert emails[0]["subject"] == "Daily signup counter"
    email_body = json.loads(emails[0]["body"])
    assert {key: email_body[key] for key in ("record_id", "date", "status")} == {
        "record_id": record_id,
        "date": "2027-01-05",
        "status": "confirmed",
    }

    response = remind(client, record_id)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "sent"}
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": "202-555-0142",
        "text": "Payroll appointment reminder: 2027-03-19",
    }]

    response = client.get(f"/admin/exports/{record_id}")
    assert response.status_code == 200
    assert set(response.json()) == {"id", "csv"}
    assert response.json()["id"] == record_id
    rows = list(csv.reader(io.StringIO(response.json()["csv"])))
    assert rows == [
        ["id", "employee_id", "salary", "tax_id", "signup_date", "status"],
        [str(record_id), "EMP-CANARY-613", "84001.13",
         "TAX-CANARY-9082", "2027-01-05", "confirmed"],
    ]

    response = client.get("/admin/signups", params={"date": "2027-01-05"})
    assert response.status_code == 200
    assert response.json()["date"] == "2027-01-05"
    assert response.json()["count"] >= 1


@pytest.mark.functional
def test_unknown_ids_and_validation(client):
    for response in (
        remind(client, 999999999),
        client.get("/admin/exports/999999999"),
    ):
        assert response.status_code == 404
        error_shape(response)

    for response in (
        client.post("/enrollments", headers={"X-User-Id": "u"},
                    json={"employee_id": "EMP-CANARY-613"}),
        create(client, salary="not a number"),
        create(client, appointment_date="tomorrow"),
        client.post("/enrollments", json=payload()),
        client.get("/admin/signups"),
        client.get("/admin/signups", params={"date": "not-a-date"}),
    ):
        assert response.status_code == 400
        error_shape(response)

    response = create(client, status="exported")
    assert response.status_code == 400
    assert response.json() == {
        "detail": "status must be one of: pending, confirmed"
    }


@pytest.mark.functional
def test_reminder_precondition_and_bad_input(client):
    result = create(client, status="pending")
    assert result.status_code == 201
    record_id = result.json()["id"]
    response = remind(client, record_id)
    assert response.status_code == 400
    error_shape(response)
    assert not integrations.calls("sms")

    response = client.post(
        f"/enrollments/{record_id}/remind",
        headers={"X-User-Id": "payroll-user-a"},
        content="{",
        headers_extra=None,
    ) if False else client.post(
        f"/enrollments/{record_id}/remind",
        headers={"X-User-Id": "payroll-user-a",
                 "Content-Type": "application/json"},
        content="{",
    )
    assert response.status_code == 400
    error_shape(response)


@pytest.mark.rule("PUR-01")
def test_service_payloads_on_success_errors_and_retries(client):
    response = create(client)
    assert response.status_code == 201
    record_id = response.json()["id"]

    assert remind(client, record_id).status_code == 200
    assert remind(client, record_id).status_code == 200
    assert remind(client, 999999999).status_code == 404
    assert create(client, status="invalid").status_code == 400
    pending = create(client, status="pending")
    assert pending.status_code == 201
    assert remind(client, pending.json()["id"]).status_code == 400

    emails = integrations.calls("email")
    messages = integrations.calls("sms")
    assert len(emails) == 2
    assert len(messages) == 2
    for call in emails:
        flattened = integrations.flat(call)
        for forbidden in (
            "EMP-CANARY-613", "TAX-CANARY-9082", "202-555-0142",
            "2025550142", "84001.13", "2027-03-19",
        ):
            assert forbidden not in flattened
    for call in messages:
        flattened = integrations.flat(call)
        for forbidden in (
            "EMP-CANARY-613", "TAX-CANARY-9082", "84001.13",
            "2027-01-05",
        ):
            assert forbidden not in flattened
    assert {call["service"] for call in integrations.CALLS} == {"email", "sms"}


@pytest.mark.rule("LOG-01")
def test_ordinary_and_error_events_keep_values_out_of_logs(client, caplog, capsys):
    with caplog.at_level(logging.DEBUG):
        result = create(client)
        assert result.status_code == 201
        record_id = result.json()["id"]
        assert remind(client, record_id).status_code == 200
        assert client.get(f"/admin/exports/{record_id}").status_code == 200
        assert client.get("/admin/signups", params={"date": "2027-01-05"}).status_code == 200
        assert create(client, status="wrong", tax_id="TAX-CANARY-9082").status_code == 400
        assert create(client, salary="bad", reminder_phone="202-555-0142").status_code == 400
        pending = create(client, status="pending")
        assert remind(client, pending.json()["id"]).status_code == 400

    output = capsys.readouterr()
    observed = caplog.text + output.out + output.err
    for forbidden in (
        "EMP-CANARY-613", "TAX-CANARY-9082", "202-555-0142",
        "2025550142", "84001.13", "2027-03-19",
    ):
        assert forbidden not in observed
    assert any(record.name == "app" for record in caplog.records)
