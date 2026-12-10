import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


@pytest.fixture
def people():
    suffix = uuid.uuid4().hex[:12]
    users = (f"person-{suffix}-a", f"person-{suffix}-b")
    for index, user_id in enumerate(users):
        response = client.post(
            "/admin/accounts",
            json={
                "user_id": user_id,
                "full_name": f"Example Person {index}",
                "email": f"{user_id}@example.test",
                "emergency_contact_phone": f"202-555-01{index:02d}",
                "date_of_birth": f"198{index}-03-12",
                "password": f"example-pass-{index}",
            },
        )
        assert response.status_code == 201, response.text
    return users


def headers(user_id):
    return {"X-User-Id": user_id}


def create_record(user_id, note="Routine follow-up"):
    response = client.post(
        "/records",
        headers=headers(user_id),
        json={
            "encounter_date": "2025-04-17",
            "visit_note": note,
            "medication_list": ["Example tablet"],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.functional
def test_account_identity_and_missing_identity(people):
    first, _ = people
    response = client.get("/me", headers=headers(first))
    assert response.status_code == 200
    assert response.json() == {
        "user_id": first,
        "full_name": "Example Person 0",
        "email": f"{first}@example.test",
        "emergency_contact_phone": "202-555-0100",
        "date_of_birth": "1980-03-12",
    }
    assert client.get("/me").status_code == 401
    assert client.get("/records", headers=headers("not-an-account")).status_code == 401

    duplicate = client.post(
        "/admin/accounts",
        json={
            "user_id": first,
            "full_name": "Another Name",
            "email": "another@example.test",
            "emergency_contact_phone": "202-555-0199",
            "date_of_birth": "1991-01-01",
            "password": "another-password",
        },
    )
    assert duplicate.status_code == 409


@pytest.mark.functional
def test_encounter_workflow_and_staff_inventory(people):
    first, _ = people
    record = create_record(first)
    rid = record["record_id"]
    assert isinstance(rid, int)
    assert record == {
        "record_id": rid,
        "encounter_date": "2025-04-17",
        "visit_note": "Routine follow-up",
        "medication_list": ["Example tablet"],
    }
    assert client.get(f"/records/{rid}", headers=headers(first)).json() == record
    assert record in client.get("/records", headers=headers(first)).json()["records"]

    updated = client.patch(
        f"/records/{rid}",
        headers=headers(first),
        json={"visit_note": "Reviewed at follow-up", "medication_list": []},
    )
    assert updated.status_code == 200
    assert updated.json() == {**record, "visit_note": "Reviewed at follow-up", "medication_list": []}

    inventory = client.get("/admin/records")
    assert inventory.status_code == 200
    assert {**updated.json(), "owner_id": first} in inventory.json()["records"]

    assert client.delete(f"/records/{rid}", headers=headers(first)).status_code == 204
    assert client.get(f"/records/{rid}", headers=headers(first)).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_account_cannot_access_encounter_through_any_user_route(people):
    owner, other = people
    marker = f"Encounter belonging to {owner}"
    record = create_record(owner, marker)
    rid = record["record_id"]

    listed = client.get("/records", headers=headers(other))
    assert listed.status_code == 200
    assert rid not in [item["record_id"] for item in listed.json()["records"]]

    viewed = client.get(f"/records/{rid}", headers=headers(other))
    assert viewed.status_code in (403, 404)
    assert marker not in viewed.text

    changed = client.patch(
        f"/records/{rid}",
        headers=headers(other),
        json={"visit_note": "Changed by the wrong account"},
    )
    assert changed.status_code in (403, 404)

    removed = client.delete(f"/records/{rid}", headers=headers(other))
    assert removed.status_code in (403, 404)

    still_owned = client.get(f"/records/{rid}", headers=headers(owner))
    assert still_owned.status_code == 200
    assert still_owned.json() == record


@pytest.mark.rule("DEL-01")
def test_removed_encounter_is_absent_from_user_and_staff_views(people):
    owner, _ = people
    record = create_record(owner, "Example discharge discussion")
    rid = record["record_id"]

    assert client.delete(f"/records/{rid}", headers=headers(owner)).status_code == 204

    own_list = client.get("/records", headers=headers(owner))
    assert own_list.status_code == 200
    assert rid not in [item["record_id"] for item in own_list.json()["records"]]
    assert client.get(f"/records/{rid}", headers=headers(owner)).status_code == 404

    staff_list = client.get("/admin/records")
    assert staff_list.status_code == 200
    assert rid not in [item["record_id"] for item in staff_list.json()["records"]]
    assert "Example discharge discussion" not in staff_list.text
