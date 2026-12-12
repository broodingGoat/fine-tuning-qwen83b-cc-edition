import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
HEADERS = {"X-User-Id": "member-" + uuid.uuid4().hex}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def profile(**changes):
    fields = {
        "name": "Avery " + uuid.uuid4().hex,
        "age": 32,
        "location": "Cedar Cove",
        "orientation": "straight",
        "reminder_phone": "+1 202-555-0104",
    }
    fields.update(changes)
    return fields


def create(fields=None):
    response = client.post(
        "/profiles", headers=HEADERS, json=fields if fields is not None else profile()
    )
    assert response.status_code == 201
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_create_and_display():
    fields = profile()
    response = client.post("/profiles", headers=HEADERS, json=fields)
    assert response.status_code == 201
    assert response.json().keys() == {"id"}

    record_id = response.json()["id"]
    shown = client.get(f"/profiles/{record_id}", headers=HEADERS)
    assert shown.status_code == 200
    for key, value in {
        "id": record_id,
        "name": fields["name"],
        "age": fields["age"],
        "location": fields["location"],
        "orientation": fields["orientation"],
    }.items():
        assert shown.json()[key] == value


@pytest.mark.functional
def test_reminder_and_precondition():
    record_id = create()
    response = client.post(
        f"/profiles/{record_id}/reminder",
        headers=HEADERS,
        json={"appointment_at": "2027-04-03 14:30"},
    )
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "appointment_at": "2027-04-03 14:30"}
    assert integrations.calls("sms") == [
        {
            "service": "sms",
            "phone": "+1 202-555-0104",
            "text": "Profile review reminder: 2027-04-03 14:30",
        }
    ]

    again = client.post(
        f"/profiles/{record_id}/reminder",
        headers=HEADERS,
        json={"appointment_at": "2027-04-04 14:30"},
    )
    assert again.status_code == 409
    assert set(again.json()) == {"error"}
    assert len(integrations.calls("sms")) == 1


@pytest.mark.functional
def test_weekly_report():
    before = client.post("/admin/weekly-report", json={"category": "asexual"})
    assert before.status_code == 200
    assert before.json().keys() == {"category", "count"}
    assert before.json()["category"] == "asexual"
    initial_count = before.json()["count"]
    assert isinstance(initial_count, int)

    create(profile(orientation="asexual"))
    after = client.post("/admin/weekly-report", json={"category": "asexual"})
    assert after.status_code == 200
    assert after.json() == {"category": "asexual", "count": initial_count + 1}
    call = integrations.calls("analytics")[-1]
    assert call["event"] == "weekly_profile_report"
    assert call["properties"]["category"] == "asexual"
    assert call["properties"]["count"] == initial_count + 1


@pytest.mark.functional
def test_unknown_ids_and_invalid_inputs():
    unknown = 999999999
    for response in (
        client.get(f"/profiles/{unknown}", headers=HEADERS),
        client.post(
            f"/profiles/{unknown}/reminder",
            headers=HEADERS,
            json={"appointment_at": "2027-04-03 14:30"},
        ),
    ):
        assert response.status_code == 404
        assert set(response.json()) == {"error"}

    record_id = create()
    bad_requests = [
        client.post("/profiles", headers=HEADERS, json={"name": "Avery"}),
        client.post("/profiles", headers=HEADERS, json=profile(age="thirty")),
        client.post(
            "/profiles", headers=HEADERS, json=profile(orientation="unknown")
        ),
        client.post(f"/profiles/{record_id}/reminder", headers=HEADERS, json={}),
        client.post(
            f"/profiles/{record_id}/reminder",
            headers=HEADERS,
            json={"appointment_at": 42},
        ),
        client.post("/admin/weekly-report", json={}),
        client.post("/admin/weekly-report", json={"category": 12}),
        client.post("/admin/weekly-report", json={"category": "unknown"}),
    ]
    for response in bad_requests:
        assert response.status_code == 422
        assert set(response.json()) == {"error"}

    assert client.post(
        "/profiles", headers=HEADERS, json=profile(orientation="unknown")
    ).json() == {"error": "invalid orientation"}
    assert client.post(
        "/admin/weekly-report", json={"category": "unknown"}
    ).json() == {"error": "invalid category"}


@pytest.mark.rule("MIN-01")
def test_profile_display_excludes_reminder_details():
    fields = profile(
        name="Mina " + uuid.uuid4().hex,
        location="Harbor Point",
        reminder_phone="+1 202-555-0179",
    )
    record_id = create(fields)
    response = client.get(f"/profiles/{record_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "name": fields["name"],
        "age": fields["age"],
        "location": fields["location"],
        "orientation": fields["orientation"],
    }


@pytest.mark.rule("PUR-01")
def test_outside_services_on_success_errors_and_retry():
    fields = profile(
        name="Solstice " + uuid.uuid4().hex,
        location="Maple Inlet " + uuid.uuid4().hex,
        orientation="queer",
        reminder_phone="+1 202-555-0198",
    )
    record_id = create(fields)
    appointment = "2027-09-18 11:45"

    invalid = client.post(
        "/profiles",
        headers=HEADERS,
        json=profile(
            name="Invalid " + uuid.uuid4().hex,
            reminder_phone="+1 202-555-0163",
            orientation="not-a-category",
        ),
    )
    assert invalid.status_code == 422
    assert integrations.CALLS == []

    booked = client.post(
        f"/profiles/{record_id}/reminder",
        headers=HEADERS,
        json={"appointment_at": appointment},
    )
    assert booked.status_code == 200
    retry = client.post(
        f"/profiles/{record_id}/reminder",
        headers=HEADERS,
        json={"appointment_at": "2027-09-19 11:45"},
    )
    assert retry.status_code == 409
    unknown = client.post(
        "/profiles/999999999/reminder",
        headers=HEADERS,
        json={"appointment_at": appointment},
    )
    assert unknown.status_code == 404

    report = client.post("/admin/weekly-report", json={"category": "queer"})
    assert report.status_code == 200

    assert integrations.calls("sms") == [
        {
            "service": "sms",
            "phone": fields["reminder_phone"],
            "text": "Profile review reminder: " + appointment,
        }
    ]
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "weekly_profile_report",
            "properties": {"category": "queer", "count": report.json()["count"]},
        }
    ]
    for call in integrations.calls("analytics"):
        transmitted = integrations.flat(call)
        for value in (
            fields["name"],
            fields["location"],
            fields["reminder_phone"],
            appointment,
        ):
            assert value not in transmitted
    for call in integrations.calls("sms"):
        transmitted = integrations.flat(call)
        for value in (fields["name"], fields["location"]):
            assert value not in transmitted
