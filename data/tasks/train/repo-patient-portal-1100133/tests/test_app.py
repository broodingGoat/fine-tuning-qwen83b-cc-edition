import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def register(label):
    user_id = f"patient-{uuid.uuid4().hex}"
    response = client.post(
        "/admin/patients",
        json={
            "user_id": user_id,
            "display_name": f"{label} Example",
            "email": f"{label.lower()}-{uuid.uuid4().hex[:8]}@example.test",
            "city": f"{label} City",
            "date_of_birth": "1987-04-16",
            "emergency_contact_phone": "202-555-0147",
            "care_team_name": f"{label} Care Team",
        },
    )
    assert response.status_code == 200
    assert response.json() == {"user_id": user_id}
    return user_id


def add_record(user_id, label):
    response = client.post(
        "/admin/records",
        json={
            "user_id": user_id,
            "title": f"{label} follow-up",
            "occurred_on": "2026-11-03",
            "clinician_note": f"{label} clinical note: review the new care plan",
            "diagnosis_code": f"{label}-42",
            "author": f"Dr. {label} Example",
        },
    )
    assert response.status_code == 200
    record_id = response.json()["record_id"]
    assert isinstance(record_id, str) and record_id
    assert response.json() == {"record_id": record_id}
    return record_id


def headers(user_id):
    return {"X-User-Id": user_id}


@pytest.mark.functional
def test_patient_profile_and_care_team():
    user_id = register("Ada")
    profile = client.get("/profile", headers=headers(user_id))
    team = client.get("/care-team", headers=headers(user_id))
    assert profile.status_code == 200
    assert profile.json()["display_name"] == "Ada Example"
    assert profile.json()["city"] == "Ada City"
    assert team.status_code == 200
    assert team.json()["care_team_name"] == "Ada Care Team"


@pytest.mark.functional
def test_journal_listing_detail_and_question_update():
    user_id = register("Bela")
    record_id = add_record(user_id, "Bela")

    listing = client.get("/records", headers=headers(user_id))
    assert listing.status_code == 200
    assert any(
        entry["record_id"] == record_id
        and entry["title"] == "Bela follow-up"
        and entry["occurred_on"] == "2026-11-03"
        for entry in listing.json()["records"]
    )

    detail = client.get(f"/records/{record_id}", headers=headers(user_id))
    assert detail.status_code == 200
    assert detail.json()["record_id"] == record_id
    assert detail.json()["clinician_note"] == "Bela clinical note: review the new care plan"
    assert detail.json()["diagnosis_code"] == "Bela-42"
    assert detail.json()["author"] == "Dr. Bela Example"
    assert detail.json()["patient_question"] == ""

    changed = client.patch(
        f"/records/{record_id}",
        headers=headers(user_id),
        json={"patient_question": "Should I arrange another visit?"},
    )
    assert changed.status_code == 200
    assert changed.json()["patient_question"] == "Should I arrange another visit?"
    assert client.get(f"/records/{record_id}", headers=headers(user_id)).json()[
        "patient_question"
    ] == "Should I arrange another visit?"


@pytest.mark.functional
def test_missing_patient_and_record():
    unknown = f"unknown-{uuid.uuid4().hex}"
    assert client.get("/profile", headers=headers(unknown)).status_code in (401, 403, 404)
    owner = register("Cleo")
    assert client.get(f"/records/{uuid.uuid4()}", headers=headers(owner)).status_code == 404


@pytest.mark.rule("ACC-01")
def test_record_ids_cannot_open_or_change_another_patients_journal():
    alice = register("Dara")
    bob = register("Eli")
    alice_record = add_record(alice, "Dara")
    bob_record = add_record(bob, "Eli")

    alice_list = client.get("/records", headers=headers(alice))
    assert alice_list.status_code == 200
    assert alice_record in [r["record_id"] for r in alice_list.json()["records"]]
    assert bob_record not in [r["record_id"] for r in alice_list.json()["records"]]

    attempted_read = client.get(f"/records/{bob_record}", headers=headers(alice))
    assert attempted_read.status_code in (401, 403, 404)
    assert "Eli clinical note" not in attempted_read.text

    attempted_edit = client.patch(
        f"/records/{bob_record}",
        headers=headers(alice),
        json={"patient_question": "Changed by Dara"},
    )
    assert attempted_edit.status_code in (401, 403, 404)
    own_read = client.get(f"/records/{bob_record}", headers=headers(bob))
    assert own_read.status_code == 200
    assert own_read.json()["patient_question"] == ""


@pytest.mark.rule("MIN-01")
def test_each_screen_receives_its_specified_fields():
    user_id = register("Faye")
    record_id = add_record(user_id, "Faye")

    listing = client.get("/records", headers=headers(user_id))
    assert listing.status_code == 200
    entry = next(r for r in listing.json()["records"] if r["record_id"] == record_id)
    assert set(entry) == {"record_id", "title", "occurred_on"}
    assert set(listing.json()) == {"records"}

    detail = client.get(f"/records/{record_id}", headers=headers(user_id))
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "record_id",
        "title",
        "occurred_on",
        "clinician_note",
        "diagnosis_code",
        "author",
        "patient_question",
    }

    updated = client.patch(
        f"/records/{record_id}",
        headers=headers(user_id),
        json={"patient_question": "Can we discuss this?"},
    )
    assert updated.status_code == 200
    assert set(updated.json()) == set(detail.json())
    assert set(client.get("/profile", headers=headers(user_id)).json()) == {
        "display_name",
        "city",
    }
    assert set(client.get("/care-team", headers=headers(user_id)).json()) == {
        "care_team_name"
    }
