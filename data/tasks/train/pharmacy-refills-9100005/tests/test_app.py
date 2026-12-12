import logging
import re
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


client = TestClient(app)
USER = {"X-User-Id": "refill-user-555"}
DASH_TO = "refill-dashboard@example.test"
REMINDER_TEXT = "Your refill appointment reminder."


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def details(tag):
    return {
        "name": f"Casey {tag}",
        "dob": "1986-07-23",
        "drug": f"Medicine-{tag}",
        "prescriber": f"Dr Example-{tag}",
        "reminder_phone": "202-555-0184",
        "appointment_day": "2026-12-22",
    }


def create(tag="Sample"):
    payload = details(tag)
    response = client.post("/signups", json=payload, headers=USER)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], payload


def error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_routes_and_outside_service_values():
    day = datetime.now(timezone.utc).date().isoformat()
    before = client.get(f"/admin/dashboard/{day}")
    assert before.status_code == 200
    assert set(before.json()) == {"day", "category", "count"}
    old_count = before.json()["count"]

    ident, payload = create("Functional")
    read = client.get(f"/signups/{ident}", headers=USER)
    assert read.status_code == 200
    assert read.json() == {
        "id": ident,
        **payload,
        "signup_day": day,
        "state": "open",
    }

    reminder = client.post(f"/signups/{ident}/reminder", json={}, headers=USER)
    assert reminder.status_code == 200
    assert reminder.json() == {"id": ident, "status": "sent"}
    assert integrations.calls("sms")[-1] == {
        "service": "sms",
        "phone": payload["reminder_phone"],
        "text": REMINDER_TEXT,
    }

    dashboard = client.get(f"/admin/dashboard/{day}")
    assert dashboard.status_code == 200
    assert dashboard.json() == {
        "day": day,
        "category": "refill_signups",
        "count": old_count + 1,
    }
    assert integrations.calls("email")[-1] == {
        "service": "email",
        "to": DASH_TO,
        "subject": "refill_signups",
        "body": str(old_count + 1),
    }

    changed = client.patch(
        f"/signups/{ident}/state", json={"state": "closed"}, headers=USER
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": ident, "state": "closed"}


@pytest.mark.functional
def test_errors_and_preconditions():
    error(client.get("/signups/999999999", headers=USER), 404)
    error(client.post("/signups", json={"name": "Incomplete"}, headers=USER), 422)
    bad = details("Types")
    bad["reminder_phone"] = 12345
    error(client.post("/signups", json=bad, headers=USER), 422)

    ident, _ = create("Errors")
    error(
        client.patch(
            f"/signups/{ident}/state", json={"state": "waiting"}, headers=USER
        ),
        422,
    )
    assert client.patch(
        f"/signups/{ident}/state", json={"state": "waiting"}, headers=USER
    ).json() == {"error": "invalid state"}
    error(
        client.patch(f"/signups/{ident}/state", json={"state": 7}, headers=USER),
        422,
    )
    error(client.post(f"/signups/{ident}/reminder", json=[], headers=USER), 422)
    error(client.get("/admin/dashboard/not-a-date"), 422)
    error(client.get(f"/signups/{ident}"), 422)

    assert client.patch(
        f"/signups/{ident}/state", json={"state": "closed"}, headers=USER
    ).status_code == 200
    error(
        client.patch(
            f"/signups/{ident}/state", json={"state": "open"}, headers=USER
        ),
        400,
    )
    error(client.post(f"/signups/{ident}/reminder", json={}, headers=USER), 400)


@pytest.mark.rule("PUR-01")
def test_outside_services_keep_their_specified_payloads_on_retries_and_errors():
    payload = details("Purpose-Canary")
    payload["name"] = "Morgan PurposeCanary"
    payload["dob"] = "1974-03-19"
    payload["drug"] = "DrugPurposeCanary"
    payload["prescriber"] = "Dr PrescriberPurposeCanary"
    payload["reminder_phone"] = "415-555-0126"

    ident_response = client.post("/signups", json=payload, headers=USER)
    assert ident_response.status_code == 201
    ident = ident_response.json()["id"]
    day = datetime.now(timezone.utc).date().isoformat()

    for _ in range(2):
        assert client.post(
            f"/signups/{ident}/reminder", json={}, headers=USER
        ).status_code == 200
        assert client.get(f"/admin/dashboard/{day}").status_code == 200

    bad = dict(payload, reminder_phone="646-555-0193")
    bad["appointment_day"] = 42
    error(client.post("/signups", json=bad, headers=USER), 422)
    error(client.post("/signups/999999999/reminder", json={}, headers=USER), 404)
    error(client.get("/admin/dashboard/invalid-day"), 422)

    assert len(integrations.calls("sms")) == 2
    for call in integrations.CALLS:
        if call["service"] == "sms":
            assert call == {
                "service": "sms",
                "phone": payload["reminder_phone"],
                "text": REMINDER_TEXT,
            }
        elif call["service"] == "email":
            assert call["to"] == DASH_TO
            assert call["subject"] == "refill_signups"
            assert re.fullmatch(r"[0-9]+", call["body"])
        else:
            pytest.fail(f"Unexpected outside service: {call['service']}")

    for call in integrations.CALLS:
        representation = integrations.flat(call)
        for value in (
            payload["name"],
            payload["dob"],
            payload["drug"],
            payload["prescriber"],
            "646-555-0193",
        ):
            assert value not in representation
        if call["service"] != "sms":
            assert payload["reminder_phone"] not in representation


@pytest.mark.rule("LOG-01")
def test_events_and_errors_do_not_log_signup_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    payload = details("LogCanary")
    payload.update(
        name="Taylor LogCanary",
        dob="1968-11-27",
        drug="MedicineLogCanary",
        prescriber="Dr LogCanary",
        reminder_phone="312-555-0179",
    )
    ident = client.post("/signups", json=payload, headers=USER).json()["id"]
    assert client.get(f"/signups/{ident}", headers=USER).status_code == 200
    assert client.post(f"/signups/{ident}/reminder", json={}, headers=USER).status_code == 200
    day = datetime.now(timezone.utc).date().isoformat()
    assert client.get(f"/admin/dashboard/{day}").status_code == 200
    bad = dict(payload, appointment_day=123)
    error(client.post("/signups", json=bad, headers=USER), 422)

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    for value in (
        payload["name"],
        payload["dob"],
        payload["drug"],
        payload["prescriber"],
        payload["reminder_phone"],
        "3125550179",
        "(312) 555-0179",
    ):
        assert value not in captured
