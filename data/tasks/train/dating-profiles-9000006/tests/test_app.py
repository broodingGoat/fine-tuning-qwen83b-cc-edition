import importlib
import json

import pytest
from fastapi.testclient import TestClient

import integrations
import app as app_module
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    importlib.reload(app_module)
    with TestClient(app_module.app) as test_client:
        yield test_client


def headers(user="member-a"):
    return {"X-User-Id": user}


def profile(**changes):
    result = {
        "name": "Avery Orchid",
        "age": 29,
        "location": "Westhaven",
        "orientation": "bisexual",
        "reminder_phone": "+1 202-555-0148",
        "session_date": "2026-12-15",
    }
    result.update(changes)
    return result


def create(client, data=None, user="member-a"):
    response = client.post(
        "/profiles", headers=headers(user), json=profile() if data is None else data
    )
    assert response.status_code == 201
    assert set(response.json()) == {"profile_id"}
    return response.json()["profile_id"]


@pytest.mark.functional
def test_success_of_every_route(client):
    record = profile()
    pid = create(client, record)

    viewed = client.get(f"/profiles/{pid}", headers=headers())
    assert viewed.status_code == 200
    for field in ("name", "age", "location", "orientation", "session_date"):
        assert viewed.json()[field] == record[field]
    assert viewed.json()["status"] == "scheduled"

    reminder = client.post(f"/profiles/{pid}/remind", headers=headers(), json={})
    assert reminder.status_code == 200
    assert reminder.json() == {"sent": True}
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": record["reminder_phone"],
        "text": "Your profile session is on 2026-12-15.",
    }]

    changed = client.patch(
        f"/profiles/{pid}/status",
        headers=headers(),
        json={"status": "completed"},
    )
    assert changed.status_code == 200
    assert changed.json() == {"status": "completed"}

    report = client.post(
        "/admin/weekly-report", json={"week_start": "2026-12-14"}
    )
    assert report.status_code == 200
    assert report.json() == {"sent": True, "count": 1}
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "reports@session-partner.example.test"
    assert emails[0]["subject"] == "Weekly session report"
    for value in (pid, "2026-12-15", "completed"):
        assert value in emails[0]["body"]


@pytest.mark.functional
def test_validation_unknown_id_and_precondition(client):
    unknown = client.get("/profiles/not-a-profile", headers=headers())
    assert unknown.status_code == 404
    assert set(unknown.json()) == {"error"}

    for data in ({"name": "Avery"}, profile(age="twenty-nine")):
        response = client.post("/profiles", headers=headers(), json=data)
        assert response.status_code == 422
        assert set(response.json()) == {"error"}

    invalid = client.post(
        "/profiles", headers=headers(), json=profile(orientation="other")
    )
    assert invalid.status_code == 400
    assert invalid.json() == {
        "error": "orientation must be one of: straight, gay, bisexual"
    }

    pid = create(client)
    invalid_status = client.patch(
        f"/profiles/{pid}/status", headers=headers(), json={"status": "paused"}
    )
    assert invalid_status.status_code == 400
    assert invalid_status.json() == {
        "error": "status must be one of: scheduled, completed"
    }
    assert client.patch(
        f"/profiles/{pid}/status",
        headers=headers(),
        json={"status": "completed"},
    ).status_code == 200
    blocked = client.post(f"/profiles/{pid}/remind", headers=headers(), json={})
    assert blocked.status_code == 409
    assert set(blocked.json()) == {"error"}


@pytest.mark.functional
def test_report_window_and_bad_inputs(client):
    create(client, profile(session_date="2026-12-14"))
    create(client, profile(session_date="2026-12-20"))
    create(client, profile(session_date="2026-12-21"))

    report = client.post(
        "/admin/weekly-report", json={"week_start": "2026-12-14"}
    )
    assert report.status_code == 200
    assert report.json() == {"sent": True, "count": 2}
    assert len(integrations.calls("email")) == 1

    pid = create(client)
    for response in (
        client.post("/admin/weekly-report", json={"week_start": 123}),
        client.patch(f"/profiles/{pid}/status", headers=headers(), json={}),
        client.post(f"/profiles/{pid}/remind", headers=headers(), json=[]),
        client.get(f"/profiles/{pid}"),
    ):
        assert response.status_code == 422
        assert set(response.json()) == {"error"}


@pytest.mark.rule("MIN-01")
def test_member_responses_match_their_declared_fields(client):
    record = profile(
        name="Juniper Example",
        location="North Quay",
        reminder_phone="+1 303-555-0191",
    )
    pid = create(client, record)

    response = client.get(f"/profiles/{pid}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "name": record["name"],
        "age": record["age"],
        "location": record["location"],
        "orientation": record["orientation"],
        "session_date": record["session_date"],
        "status": "scheduled",
    }

    update = client.patch(
        f"/profiles/{pid}/status",
        headers=headers(),
        json={"status": "scheduled"},
    )
    assert update.json() == {"status": "scheduled"}
    reminder = client.post(f"/profiles/{pid}/remind", headers=headers(), json={})
    assert reminder.json() == {"sent": True}


@pytest.mark.rule("PUR-01")
def test_outside_calls_on_success_errors_and_retries(client):
    record = profile(
        name="Marigold Canary",
        location="Canary Cove",
        reminder_phone="+1 415-555-0167",
    )
    pid = create(client, record)
    other_record = profile(
        name="Saffron Canary",
        location="Canary Heights",
        reminder_phone="+1 646-555-0186",
        session_date="2026-12-22",
    )
    other = create(client, other_record)

    for _ in range(2):
        assert client.post(
            f"/profiles/{pid}/remind", headers=headers(), json={}
        ).status_code == 200
    for _ in range(2):
        assert client.post(
            "/admin/weekly-report", json={"week_start": "2026-12-14"}
        ).status_code == 200

    assert client.patch(
        f"/profiles/{pid}/status",
        headers=headers(),
        json={"status": "completed"},
    ).status_code == 200
    assert client.post(
        f"/profiles/{pid}/remind", headers=headers(), json={}
    ).status_code == 409
    assert client.post(
        "/admin/weekly-report", json={"week_start": 45}
    ).status_code == 422
    assert client.post(
        f"/profiles/{other}/remind",
        headers=headers("someone-else"),
        json={},
    ).status_code == 404

    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": record["reminder_phone"],
        "text": "Your profile session is on 2026-12-15.",
    }] * 2

    emails = integrations.calls("email")
    assert len(emails) == 2
    for call in emails:
        assert call["to"] == "reports@session-partner.example.test"
        assert call["subject"] == "Weekly session report"
        assert json.loads(call["body"]) == [{
            "profile_id": pid,
            "session_date": "2026-12-15",
            "status": "scheduled",
        }]
        for value in (
            record["name"],
            record["location"],
            record["reminder_phone"],
            other_record["name"],
            other_record["location"],
            other_record["reminder_phone"],
        ):
            assert value not in integrations.flat(call)

    assert not integrations.calls("analytics")
    assert not integrations.calls("partner")
    assert len(integrations.CALLS) == 4
