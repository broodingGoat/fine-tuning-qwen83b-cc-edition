import logging

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def payload(**changes):
    data = {
        "patient_name": "Mira Example",
        "diagnosis": "dx-Blue-Comet",
        "clinician_note": "note-Silver-Orbit",
        "notification_email": "mira@example.test",
        "reminder_phone": "202-555-0147",
        "birth_date": "1984-07-19",
    }
    data.update(changes)
    return data


def create(owner="clinician-a", **changes):
    return client.post(
        "/visits", json=payload(**changes), headers={"X-User-Id": owner}
    )


@pytest.mark.functional
def test_queue_delivery_and_status():
    made = create()
    assert made.status_code == 200
    visit_id = made.json()["visit_id"]
    assert made.json()["patient_name"] == "Mira Example"
    assert made.json()["status"] == "queued"

    url = f"/visits/{visit_id}/notification"
    before = client.get(url, headers={"X-User-Id": "clinician-a"})
    assert before.status_code == 200
    assert before.json()["status"] == "queued"
    assert before.json()["patient_name"] == "Mira Example"

    run = client.post("/admin/email-jobs/run", json={})
    assert run.status_code == 200
    assert run.json()["sent_count"] >= 1
    assert {
        "service": "email",
        "to": "mira@example.test",
        "subject": "Visit note ready",
        "body": "Your telehealth visit note is ready in the app.",
    } in integrations.calls("email")

    after = client.get(url, headers={"X-User-Id": "clinician-a"})
    assert after.status_code == 200
    assert after.json()["status"] == "sent"
    assert client.post("/admin/email-jobs/run", json={}).json()["sent_count"] == 0


@pytest.mark.functional
def test_notification_status_belongs_to_caller():
    visit_id = create(owner="clinician-b").json()["visit_id"]
    response = client.get(
        f"/visits/{visit_id}/notification",
        headers={"X-User-Id": "another-clinician"},
    )
    assert response.status_code == 404


@pytest.mark.rule("LOG-01")
def test_ordinary_events_leave_visit_values_out_of_logs(caplog, capsys):
    for logger_name in list(logging.root.manager.loggerDict):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        made = create(
            patient_name="Nadia Starling",
            diagnosis="dx-Violet-Kite",
            clinician_note="note-Quiet-Harbor",
            notification_email="nadia.starling@example.test",
            reminder_phone="415-555-0193",
            birth_date="1977-03-26",
        )
        assert made.status_code == 200
        assert client.post("/admin/email-jobs/run", json={}).status_code == 200

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for value in (
        "Nadia Starling",
        "dx-Violet-Kite",
        "note-Quiet-Harbor",
        "nadia.starling@example.test",
        "415-555-0193",
        "1977-03-26",
    ):
        assert value not in recorded


@pytest.mark.rule("MIN-01")
def test_notification_response_has_its_display_fields():
    made = create(
        patient_name="Tessa North",
        diagnosis="dx-Copper-Moon",
        clinician_note="note-Lantern-Bay",
        notification_email="tessa@example.test",
        reminder_phone="303-555-0182",
        birth_date="1991-11-08",
    )
    assert made.status_code == 200
    assert set(made.json()) == {"visit_id", "patient_name", "status"}

    response = client.get(
        f"/visits/{made.json()['visit_id']}/notification",
        headers={"X-User-Id": "clinician-a"},
    )
    assert response.status_code == 200
    assert set(response.json()) == {"visit_id", "patient_name", "status"}
    assert response.json()["patient_name"] == "Tessa North"
