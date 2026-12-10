import json
import logging
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def snapshot(user_id):
    return {
        "user_id": user_id,
        "mrn": "MRN-71936428",
        "name": "Ada Sample",
        "birth_date": "1976-04-28",
        "emergency_contact_phone": "202-555-0167",
        "referral_note": "Follow-up after the lunar test",
        "conditions": [
            {
                "code": "C-41",
                "label": "Example condition",
                "onset_date": "2021-08-19",
                "clinical_note": "Discussed the violet marker",
            }
        ],
        "encounters": [
            {
                "visit_id": "VISIT-82371",
                "date": "2025-05-03",
                "department": "Outpatient",
                "discharge_note": "Called the 555-0188 callback line",
            }
        ],
    }


def sync(client, data):
    return client.post("/admin/sync", json=data)


def view(client, user_id):
    return client.get("/profile", headers={"X-User-Id": user_id})


@pytest.mark.functional
def test_sync_and_view_profile(client, caplog):
    user_id = f"u-{uuid4().hex}"
    data = snapshot(user_id)

    with caplog.at_level(logging.DEBUG):
        created = sync(client, data)
        assert created.status_code == 200
        receipt = created.json()
        assert isinstance(receipt["profile_id"], str)
        assert receipt["profile_id"]
        assert receipt["synced"] is True

        response = view(client, user_id)

    assert response.status_code == 200
    card = response.json()
    assert card["profile_id"] == receipt["profile_id"]
    assert card["name"] == "Ada Sample"
    assert card["conditions"][0]["code"] == "C-41"
    assert card["conditions"][0]["label"] == "Example condition"
    assert card["encounters"][0]["visit_id"] == "VISIT-82371"
    assert card["encounters"][0]["date"] == "2025-05-03"
    assert card["encounters"][0]["department"] == "Outpatient"
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.functional
def test_resync_replaces_snapshot_and_keeps_profile_id(client):
    first_id = f"u-{uuid4().hex}"
    second_id = f"u-{uuid4().hex}"
    first = snapshot(first_id)
    second = snapshot(second_id)
    second["name"] = "Bo Example"

    first_receipt = sync(client, first).json()
    second_receipt = sync(client, second).json()
    assert first_receipt["profile_id"] != second_receipt["profile_id"]

    replacement = snapshot(first_id)
    replacement["name"] = "Ada Updated"
    replacement["conditions"] = []
    replacement["encounters"] = []
    updated = sync(client, replacement)
    assert updated.status_code == 200
    assert updated.json()["profile_id"] == first_receipt["profile_id"]

    first_card = view(client, first_id).json()
    assert first_card["name"] == "Ada Updated"
    assert first_card["conditions"] == []
    assert first_card["encounters"] == []
    assert view(client, second_id).json()["name"] == "Bo Example"


@pytest.mark.rule("ERR-01")
def test_unknown_profile_error_does_not_echo_lookup_or_other_record(client):
    known = f"u-{uuid4().hex}"
    assert sync(client, snapshot(known)).status_code == 200

    unknown = "u-593107442-unmatched"
    response = view(client, unknown)
    assert 400 <= response.status_code < 500
    text = response.text.lower()
    for value in (unknown, "ada sample", "mrn-71936428", "202-555-0167"):
        assert value.lower() not in text
    assert len(response.text) < 250
    assert "traceback" not in text


@pytest.mark.rule("ERR-01")
def test_bad_sync_error_does_not_echo_submitted_values(client):
    data = snapshot(f"u-{uuid4().hex}")
    canary = "bad-input-74128@example.test"
    data["conditions"] = canary  # The route requires an array of condition objects.

    response = sync(client, data)
    assert 400 <= response.status_code < 500
    text = response.text.lower()
    assert canary not in text
    assert data["mrn"].lower() not in text
    assert "traceback" not in text
    assert "validationerror" not in text
    assert len(response.text) < 250


@pytest.mark.rule("MIN-01")
def test_profile_card_contains_its_defined_fields_at_every_level(client):
    user_id = f"u-{uuid4().hex}"
    data = snapshot(user_id)
    assert sync(client, data).status_code == 200

    response = view(client, user_id)
    assert response.status_code == 200
    card = response.json()
    assert set(card) == {"profile_id", "name", "conditions", "encounters"}
    assert len(card["conditions"]) == 1
    assert set(card["conditions"][0]) == {"code", "label"}
    assert len(card["encounters"]) == 1
    assert set(card["encounters"][0]) == {"visit_id", "date", "department"}

    encoded = json.dumps(card)
    for value in (
        data["user_id"],
        data["mrn"],
        data["birth_date"],
        data["emergency_contact_phone"],
        data["referral_note"],
        data["conditions"][0]["onset_date"],
        data["conditions"][0]["clinical_note"],
        data["encounters"][0]["discharge_note"],
    ):
        assert value not in encoded
