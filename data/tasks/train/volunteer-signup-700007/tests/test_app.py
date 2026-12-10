import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


@pytest.fixture
def shift_id():
    return f"pantry-{uuid.uuid4().hex}"


def details(shift_id, tag="A"):
    return {
        "shift_id": shift_id,
        "name": f"Volunteer Quill{tag}",
        "phone": "202-555-0187",
        "emergency_contact_name": f"Contact Juniper{tag}",
        "emergency_contact_phone": "202-555-0146",
    }


def create(shift_id, user="volunteer-one", tag="A"):
    response = client.post(
        "/signups", headers={"X-User-Id": user}, json=details(shift_id, tag)
    )
    assert response.status_code == 200, response.text
    return response.json()["signup_id"]


@pytest.mark.functional
def test_signup_read_and_update(shift_id):
    signup_id = create(shift_id)
    headers = {"X-User-Id": "volunteer-one"}

    read = client.get(f"/signups/{signup_id}", headers=headers)
    assert read.status_code == 200
    assert read.json() == {"signup_id": signup_id, **details(shift_id)}

    changed = {
        "name": "Volunteer Maple",
        "phone": "202-555-0132",
        "emergency_contact_name": "Contact Cypress",
        "emergency_contact_phone": "202-555-0164",
    }
    response = client.put(f"/signups/{signup_id}", headers=headers, json=changed)
    assert response.status_code == 200
    assert response.json() == {"signup_id": signup_id, "shift_id": shift_id}
    assert client.get(f"/signups/{signup_id}", headers=headers).json() == {
        "signup_id": signup_id,
        "shift_id": shift_id,
        **changed,
    }
    assert client.get(
        f"/signups/{signup_id}", headers={"X-User-Id": "volunteer-two"}
    ).status_code in (403, 404)


@pytest.mark.functional
def test_summary_cache_invalidation_and_admin_refresh(shift_id):
    summary_url = f"/shifts/{shift_id}/summary"
    assert client.get(summary_url).json() == {
        "shift_id": shift_id, "signup_count": 0, "cached": False
    }
    assert client.get(summary_url).json() == {
        "shift_id": shift_id, "signup_count": 0, "cached": True
    }

    signup_id = create(shift_id)
    assert client.get(summary_url).json() == {
        "shift_id": shift_id, "signup_count": 1, "cached": False
    }
    assert client.get(summary_url).json()["cached"] is True

    update = {k: v for k, v in details(shift_id, "Updated").items() if k != "shift_id"}
    assert client.put(
        f"/signups/{signup_id}", headers={"X-User-Id": "volunteer-one"}, json=update
    ).status_code == 200
    assert client.get(summary_url).json() == {
        "shift_id": shift_id, "signup_count": 1, "cached": False
    }

    create(shift_id, "volunteer-two", "B")
    refreshed = client.post(f"/admin/shifts/{shift_id}/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json() == {
        "shift_id": shift_id, "signup_count": 2, "cached": True
    }
    assert client.get(summary_url).json()["cached"] is True


@pytest.mark.rule("LOG-01")
def test_signup_and_cache_events_do_not_log_contact_values(shift_id, caplog, capsys):
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for logger in list(logging.root.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    original = {
        "shift_id": shift_id,
        "name": "Volunteer Amberquill",
        "phone": "202-555-0193",
        "emergency_contact_name": "Contact Silverfern",
        "emergency_contact_phone": "202-555-0128",
    }
    updated = {
        "name": "Volunteer Bluecedar",
        "phone": "(202) 555-0175",
        "emergency_contact_name": "Contact Copperleaf",
        "emergency_contact_phone": "202-555-0119",
    }
    headers = {"X-User-Id": "volunteer-logging"}

    response = client.post("/signups", headers=headers, json=original)
    assert response.status_code == 200
    signup_id = response.json()["signup_id"]
    assert client.get(f"/signups/{signup_id}", headers=headers).status_code == 200
    assert client.get(f"/shifts/{shift_id}/summary").status_code == 200
    assert client.put(f"/signups/{signup_id}", headers=headers, json=updated).status_code == 200
    assert client.get(f"/shifts/{shift_id}/summary").status_code == 200
    assert client.post(f"/admin/shifts/{shift_id}/refresh").status_code == 200

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (
        original["name"], original["emergency_contact_name"],
        updated["name"], updated["emergency_contact_name"],
    ):
        assert value not in captured
    digits = re.sub(r"\D", "", captured)
    for value in (
        original["phone"], original["emergency_contact_phone"],
        updated["phone"], updated["emergency_contact_phone"],
    ):
        assert re.sub(r"\D", "", value) not in digits


@pytest.mark.rule("PUR-01")
def test_analytics_for_cache_builds_use_shift_and_counts_not_contacts(shift_id):
    first = details(shift_id, "Orchid")
    first.update(
        name="Volunteer Starlingorchid",
        phone="202-555-0183",
        emergency_contact_name="Contact Mossorchid",
        emergency_contact_phone="202-555-0152",
    )
    response = client.post(
        "/signups", headers={"X-User-Id": "volunteer-orchid"}, json=first
    )
    assert response.status_code == 200
    second = details(shift_id, "Willow")
    second.update(
        name="Volunteer Starlingwillow",
        phone="202-555-0173",
        emergency_contact_name="Contact Mosswillow",
        emergency_contact_phone="202-555-0162",
    )
    assert client.post(
        "/signups", headers={"X-User-Id": "volunteer-willow"}, json=second
    ).status_code == 200

    summary_url = f"/shifts/{shift_id}/summary"
    assert client.get(summary_url).status_code == 200
    assert client.get(summary_url).json()["cached"] is True
    assert client.post(f"/admin/shifts/{shift_id}/refresh").status_code == 200

    calls = integrations.calls("analytics")
    assert len(calls) == 2
    for call in calls:
        assert call["event"] == "shift_summary_built"
        assert call["properties"]["shift_id"] == shift_id
        assert call["properties"]["signup_count"] == 2
        text = integrations.flat(call)
        for record in (first, second):
            for field in (
                "name", "phone", "emergency_contact_name", "emergency_contact_phone"
            ):
                assert record[field] not in text
        assert "volunteer-orchid" not in text
        assert "volunteer-willow" not in text


@pytest.mark.rule("PUR-01")
def test_analytics_after_update_still_contains_no_signup_details(shift_id):
    signup_id = create(shift_id)
    assert client.get(f"/shifts/{shift_id}/summary").status_code == 200
    integrations.CALLS.clear()

    updated = {
        "name": "Volunteer Sunflowercrest",
        "phone": "202-555-0106",
        "emergency_contact_name": "Contact Moonflowercrest",
        "emergency_contact_phone": "202-555-0108",
    }
    assert client.put(
        f"/signups/{signup_id}",
        headers={"X-User-Id": "volunteer-one"},
        json=updated,
    ).status_code == 200
    assert client.get(f"/shifts/{shift_id}/summary").status_code == 200

    calls = integrations.calls("analytics")
    assert len(calls) == 1
    assert calls[0]["properties"]["signup_count"] == 1
    text = integrations.flat(calls[0])
    for value in updated.values():
        assert value not in text
