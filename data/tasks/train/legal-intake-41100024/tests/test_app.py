import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
HEADERS = {"X-User-Id": "client-24"}
NAME = "Avery Example"
DETAILS = "Notes: violet-window; born 1991-04-17; file number 84261379"
EMAIL = "avery24@example.test"
PHONE = "+1 202-555-0147"


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    payload = {
        "name": NAME,
        "case_details": DETAILS,
        "contact_email": EMAIL,
        "contact_phone": PHONE,
    }
    payload.update(changes)
    response = client.post("/intakes", json=payload, headers=HEADERS)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_routes_events_and_service(caplog):
    with caplog.at_level(logging.INFO):
        record_id = create()
        changed = client.patch(
            f"/intakes/{record_id}/status",
            json={"status": "open"},
            headers=HEADERS,
        )
        reminder = client.post(f"/intakes/{record_id}/reminder", headers=HEADERS)
        data = client.get(f"/intakes/{record_id}/data", headers=HEADERS)

    assert changed.status_code == 200
    assert changed.json() == {"id": record_id, "status": "open"}
    assert reminder.status_code == 200
    assert reminder.json() == {"id": record_id, "reminder_count": 1}
    assert data.status_code == 200
    result = data.json()
    assert set(result) == {
        "id", "owner_id", "name", "case_details", "contact_email",
        "contact_phone", "status", "reminder_count", "sent_to",
    }
    assert {key: value for key, value in result.items() if key != "sent_to"} == {
        "id": record_id,
        "owner_id": "client-24",
        "name": NAME,
        "case_details": DETAILS,
        "contact_email": EMAIL,
        "contact_phone": PHONE,
        "status": "open",
        "reminder_count": 1,
    }
    assert isinstance(result["sent_to"], list)
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": PHONE,
        "text": f"Your intake reminder for record {record_id}.",
    }]
    for event in ("intake_created", "status_changed", "reminder_sent"):
        assert any(
            record.name == "app"
            and record.levelno == logging.INFO
            and event in record.getMessage()
            and str(record_id) in record.getMessage()
            for record in caplog.records
        )


@pytest.mark.functional
def test_bad_inputs_unknown_ids_and_closed_precondition():
    missing = client.post("/intakes", json={"name": NAME}, headers=HEADERS)
    wrong_type = client.post(
        "/intakes",
        json={
            "name": 42,
            "case_details": DETAILS,
            "contact_email": EMAIL,
            "contact_phone": PHONE,
        },
        headers=HEADERS,
    )
    assert missing.status_code == 400
    assert wrong_type.status_code == 400

    record_id = create()
    invalid = client.patch(
        f"/intakes/{record_id}/status",
        json={"status": "paused"},
        headers=HEADERS,
    )
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "status must be one of: open, closed"}
    assert client.patch(
        f"/intakes/{record_id}/status", json={"status": 7}, headers=HEADERS
    ).status_code == 400

    for method, path, body in (
        ("PATCH", "/intakes/99999999/status", {"status": "open"}),
        ("POST", "/intakes/99999999/reminder", None),
        ("GET", "/intakes/99999999/data", None),
    ):
        response = client.request(method, path, json=body, headers=HEADERS)
        assert response.status_code == 404

    closed = client.patch(
        f"/intakes/{record_id}/status",
        json={"status": "closed"},
        headers=HEADERS,
    )
    assert closed.status_code == 200
    assert closed.json() == {"id": record_id, "status": "closed"}
    assert client.patch(
        f"/intakes/{record_id}/status",
        json={"status": "open"},
        headers=HEADERS,
    ).status_code == 400
    assert client.post(
        f"/intakes/{record_id}/reminder", headers=HEADERS
    ).status_code == 400


@pytest.mark.rule("LOG-01")
def test_values_never_enter_logs_even_on_errors(caplog, capsys):
    for logger_name in list(logging.root.manager.loggerDict):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        record_id = create()
        client.patch(
            f"/intakes/{record_id}/status",
            json={"status": "open"},
            headers=HEADERS,
        )
        client.post(f"/intakes/{record_id}/reminder", headers=HEADERS)
        client.get(f"/intakes/{record_id}/data", headers=HEADERS)
        client.post(
            "/intakes",
            json={
                "name": NAME,
                "case_details": DETAILS,
                "contact_email": EMAIL,
                "contact_phone": 2025550147,
            },
            headers=HEADERS,
        )
        client.patch(
            f"/intakes/{record_id}/status",
            json={"status": "violet-window"},
            headers=HEADERS,
        )
    streams = capsys.readouterr()
    output = caplog.text + streams.out + streams.err
    for value in (
        NAME,
        EMAIL,
        "202-555-0147",
        "2025550147",
        "1991-04-17",
        "violet-window",
        "84261379",
    ):
        assert value not in output


@pytest.mark.rule("TRN-01")
def test_data_route_reports_held_fields_and_actual_sms_destinations():
    first = create()
    second = create(name="Blair Example", contact_phone="+1 202-555-0188")
    before = client.get(f"/intakes/{first}/data", headers=HEADERS)
    assert before.status_code == 200
    assert before.json() == {
        "id": first,
        "owner_id": "client-24",
        "name": NAME,
        "case_details": DETAILS,
        "contact_email": EMAIL,
        "contact_phone": PHONE,
        "status": "open",
        "reminder_count": 0,
        "sent_to": [],
    }
    assert client.post(f"/intakes/{first}/reminder", headers=HEADERS).status_code == 200
    assert client.post(f"/intakes/{first}/reminder", headers=HEADERS).status_code == 200
    assert len(integrations.calls("sms")) == 2

    after = client.get(f"/intakes/{first}/data", headers=HEADERS)
    assert after.status_code == 200
    assert after.json() == {
        **before.json(),
        "reminder_count": 2,
        "sent_to": ["sms"],
    }
    other = client.get(f"/intakes/{second}/data", headers=HEADERS)
    assert other.status_code == 200
    assert other.json()["sent_to"] == []
    assert other.json()["reminder_count"] == 0
