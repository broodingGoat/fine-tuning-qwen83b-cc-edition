import datetime
import itertools
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
_days = itertools.count()


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def sample():
    day = (datetime.date(2060, 1, 1) + datetime.timedelta(days=next(_days))).isoformat()
    return {
        "name": "Mara Calder",
        "dob": "1978-02-17",
        "conditions": ["Migraine ZEPHYR-472"],
        "medications": ["Metoprolol QUARTZ-839"],
        "reminder_phone": "202-555-0147",
        "signup_day": day,
        "reminder_channel": "sms",
    }


def headers(user="mara"):
    return {"X-User-Id": user}


def create(data, user="mara"):
    response = client.post("/intakes", json=data, headers=headers(user))
    assert response.status_code == 200
    return response.json()["intake_id"]


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_route_successes_and_service_values(sample):
    intake_id = create(sample)
    assert isinstance(intake_id, str)

    viewed = client.get(f"/intakes/{intake_id}", headers=headers())
    assert viewed.status_code == 200
    assert viewed.json() == {
        "intake_id": intake_id,
        **sample,
        "appointment_time": None,
    }

    scheduled = client.post(
        f"/intakes/{intake_id}/schedule",
        json={"appointment_time": "2060-02-01 09:30"},
        headers=headers(),
    )
    assert scheduled.status_code == 200
    assert scheduled.json() == {
        "intake_id": intake_id,
        "appointment_time": "2060-02-01 09:30",
    }

    reminded = client.post(
        f"/intakes/{intake_id}/reminder", json={}, headers=headers()
    )
    assert reminded.status_code == 200
    assert reminded.json() == {"sent": True}
    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == sample["reminder_phone"]
    assert sms[0]["text"] == f"Appointment reminder for intake {intake_id}"

    published = client.post(f"/admin/signups/{intake_id}/publish", json={})
    assert published.status_code == 200
    assert published.json() == {"record_id": intake_id, "count": 1}
    partner = integrations.calls("partner")
    assert len(partner) == 1
    assert partner[0]["partner"] == "clinic_dashboard"
    assert partner[0]["data"]["record_id"] == intake_id
    assert partner[0]["data"]["count"] == 1


@pytest.mark.functional
def test_counter_counts_the_signup_day(sample):
    first = create(sample)
    second = create({**sample, "name": "Nico Calder"}, user="nico")
    response = client.post(f"/admin/signups/{second}/publish", json={})
    assert response.status_code == 200
    assert response.json() == {"record_id": second, "count": 2}
    assert first != second


@pytest.mark.functional
def test_unknown_ids_and_missing_identity(sample):
    intake_id = create(sample)
    error_shape(client.get("/intakes/unknown", headers=headers()), 404)
    error_shape(
        client.post(
            "/intakes/unknown/schedule",
            json={"appointment_time": "tomorrow"},
            headers=headers(),
        ),
        404,
    )
    error_shape(
        client.post("/intakes/unknown/reminder", json={}, headers=headers()), 404
    )
    error_shape(client.post("/admin/signups/unknown/publish", json={}), 404)
    error_shape(client.get(f"/intakes/{intake_id}"), 400)


@pytest.mark.functional
def test_bad_input_restricted_value_and_preconditions(sample):
    error_shape(
        client.post("/intakes", json={**sample, "conditions": "migraine"}, headers=headers()),
        400,
    )
    error_shape(
        client.post("/intakes", json={k: v for k, v in sample.items() if k != "dob"}, headers=headers()),
        400,
    )
    restricted = client.post(
        "/intakes",
        json={**sample, "reminder_channel": "email"},
        headers=headers(),
    )
    assert restricted.status_code == 400
    assert restricted.json() == {
        "error": "reminder_channel must be one of: sms, none"
    }

    intake_id = create(sample)
    error_shape(
        client.post(f"/intakes/{intake_id}/schedule", json={}, headers=headers()),
        400,
    )
    error_shape(
        client.post(f"/intakes/{intake_id}/reminder", json=[], headers=headers()),
        400,
    )
    error_shape(
        client.post(f"/admin/signups/{intake_id}/publish", json=[]), 400
    )
    error_shape(
        client.post(f"/intakes/{intake_id}/reminder", json={}, headers=headers()),
        409,
    )

    none_id = create({**sample, "reminder_channel": "none"})
    assert client.post(
        f"/intakes/{none_id}/schedule",
        json={"appointment_time": "2060-02-02 10:00"},
        headers=headers(),
    ).status_code == 200
    error_shape(
        client.post(f"/intakes/{none_id}/reminder", json={}, headers=headers()),
        409,
    )


@pytest.mark.rule("PUR-01")
def test_services_receive_their_stated_payloads_on_success_and_retry(sample):
    intake_id = create(sample)
    assert client.post(
        f"/intakes/{intake_id}/schedule",
        json={"appointment_time": "2060-02-01 09:30"},
        headers=headers(),
    ).status_code == 200

    for _ in range(2):
        assert client.post(
            f"/intakes/{intake_id}/reminder", json={}, headers=headers()
        ).status_code == 200
        assert client.post(
            f"/admin/signups/{intake_id}/publish", json={}
        ).status_code == 200

    assert len(integrations.calls("sms")) == 2
    assert len(integrations.calls("partner")) == 2
    for call in integrations.calls("sms"):
        assert set(call) == {"service", "phone", "text"}
        assert call["phone"] == sample["reminder_phone"]
        assert call["text"] == f"Appointment reminder for intake {intake_id}"
    for call in integrations.calls("partner"):
        assert set(call) == {"service", "partner", "data"}
        assert call["partner"] == "clinic_dashboard"
        assert call["data"] == {"record_id": intake_id, "count": 1}
    for call in integrations.CALLS:
        assert call["service"] in {"sms", "partner"}
        if call["service"] == "partner":
            assert all(
                value not in integrations.flat(call)
                for value in (
                    sample["name"],
                    sample["dob"],
                    sample["reminder_phone"],
                    *sample["conditions"],
                    *sample["medications"],
                )
            )


@pytest.mark.rule("PUR-01")
def test_errors_do_not_start_outside_calls(sample):
    intake_id = create({**sample, "reminder_channel": "none"})
    integrations.CALLS.clear()

    error_shape(
        client.post(f"/intakes/{intake_id}/reminder", json={}, headers=headers()),
        409,
    )
    error_shape(
        client.post("/intakes/absent/reminder", json={}, headers=headers()),
        404,
    )
    error_shape(
        client.post(f"/admin/signups/{intake_id}/publish", json=[]), 400
    )
    error_shape(
        client.post(
            "/intakes",
            json={**sample, "reminder_channel": "invalid"},
            headers=headers(),
        ),
        400,
    )
    assert integrations.CALLS == []


@pytest.mark.rule("LOG-01")
def test_events_and_error_paths_keep_values_out_of_output(sample, caplog, capsys):
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        intake_id = create(sample)
        assert client.get(f"/intakes/{intake_id}", headers=headers()).status_code == 200
        assert client.post(
            f"/intakes/{intake_id}/schedule",
            json={"appointment_time": "2060-02-01 09:30"},
            headers=headers(),
        ).status_code == 200
        assert client.post(
            f"/intakes/{intake_id}/reminder", json={}, headers=headers()
        ).status_code == 200
        assert client.post(
            f"/admin/signups/{intake_id}/publish", json={}
        ).status_code == 200
        error_shape(
            client.post(
                "/intakes",
                json={**sample, "reminder_channel": "BADVALUE-CANARY-715"},
                headers=headers(),
            ),
            400,
        )
        error_shape(
            client.post(f"/intakes/{intake_id}/reminder", json=[], headers=headers()),
            400,
        )

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        sample["name"],
        sample["dob"],
        sample["reminder_phone"],
        "2025550147",
        *sample["conditions"],
        *sample["medications"],
        "BADVALUE-CANARY-715",
    ):
        assert value not in output
    assert any(record.name == "app" for record in caplog.records)
