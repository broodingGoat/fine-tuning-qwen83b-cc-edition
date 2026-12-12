import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def empty_store():
    app.state.records.clear()
    app.state.bookings.clear()
    app.state.next_application = 1
    app.state.next_booking = 1
    yield


def headers():
    return {"X-User-Id": f"renter-{uuid.uuid4().hex}"}


def required():
    return {
        "applicant_name": "Example Applicant",
        "annual_income": 72000,
        "prior_addresses": ["12 Example Lane"],
    }


def create(h, body=None):
    return client.post("/applications", headers=h, json=required() if body is None else body)


@pytest.mark.functional
def test_create_defaults_and_detail():
    h = headers()
    response = create(h)
    assert response.status_code == 200
    application_id = response.json()["id"]
    assert response.json() == {"id": application_id}

    detail = client.get(f"/applications/{application_id}", headers=h)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": application_id,
        "owner_id": h["X-User-Id"],
        **required(),
        "preferred_neighborhoods": [],
        "accepts_updates": True,
        "status": "draft",
    }


@pytest.mark.functional
def test_all_fields_patch_one_field_and_empty_patch():
    h = headers()
    supplied = {
        **required(),
        "preferred_neighborhoods": ["North End", "Riverfront"],
        "accepts_updates": False,
    }
    created = create(h, supplied)
    assert created.status_code == 200
    application_id = created.json()["id"]
    path = f"/applications/{application_id}"
    original = client.get(path, headers=h)
    assert original.status_code == 200
    assert original.json() == {
        "id": application_id,
        "owner_id": h["X-User-Id"],
        **supplied,
        "status": "draft",
    }

    changed = client.patch(path, headers=h, json={"annual_income": 81000})
    assert changed.status_code == 200
    assert changed.json() == {**original.json(), "annual_income": 81000}

    unchanged = client.patch(path, headers=h, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_viewing_booking_total_and_admin_list():
    h = headers()
    empty = client.get("/admin/applications")
    assert empty.status_code == 200
    assert empty.json() == {"applications": []}

    created = create(h)
    assert created.status_code == 200
    application_id = created.json()["id"]
    booking = client.post(
        f"/applications/{application_id}/viewing-bookings",
        headers=h,
        json={"slots": [
            {"slot_code": "SAT-AM", "seats": 2},
            {"slot_code": "SUN-PM", "seats": 3},
        ]},
    )
    assert booking.status_code == 200
    assert booking.json() == {
        "id": booking.json()["id"],
        "application_id": application_id,
        "total_seats": 5,
    }

    listing = client.get("/admin/applications")
    assert listing.status_code == 200
    assert set(listing.json()) == {"applications"}
    assert [
        {key: row[key] for key in ("id", "applicant_name", "status")}
        for row in listing.json()["applications"]
    ] == [{
        "id": application_id,
        "applicant_name": "Example Applicant",
        "status": "draft",
    }]


@pytest.mark.functional
def test_bad_input_statuses_and_unknown_ids():
    h = headers()
    assert create(h, {"applicant_name": "Incomplete"}).status_code == 400
    assert create(h, {**required(), "annual_income": "72000"}).status_code == 400
    assert create(h, {**required(), "preferred_neighborhoods": "Downtown"}).status_code == 400
    assert create(h, {**required(), "accepts_updates": "yes"}).status_code == 400
    assert create(h, {**required(), "prior_addresses": [3]}).status_code == 400

    created = create(h)
    assert created.status_code == 200
    path = f"/applications/{created.json()['id']}"
    assert client.patch(path, headers=h, json={"annual_income": "higher"}).status_code == 400
    assert client.patch(path, headers=h, json={"preferred_neighborhoods": [5]}).status_code == 400
    invalid = client.patch(path, headers=h, json={"status": "withdrawn"})
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid status"}

    booking_path = path + "/viewing-bookings"
    assert client.post(booking_path, headers=h, json={}).status_code == 400
    assert client.post(
        booking_path, headers=h, json={"slots": [{"slot_code": "AM", "seats": 0}]}
    ).status_code == 400
    assert client.post(
        booking_path, headers=h, json={"slots": [{"slot_code": "AM", "seats": "2"}]}
    ).status_code == 400

    missing = "/applications/999999"
    assert client.get(missing, headers=h).status_code == 404
    assert client.patch(missing, headers=h, json={}).status_code == 404
    assert client.post(
        missing + "/viewing-bookings", headers=h, json={"slots": []}
    ).status_code == 404


@pytest.mark.functional
def test_submitted_application_cannot_be_changed():
    h = headers()
    created = create(h)
    assert created.status_code == 200
    path = f"/applications/{created.json()['id']}"
    submitted = client.patch(path, headers=h, json={"status": "submitted"})
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "submitted"
    rejected = client.patch(path, headers=h, json={"annual_income": 80000})
    assert rejected.status_code == 400
    assert isinstance(rejected.json().get("error"), str)
    assert client.get(path, headers=h).json()["annual_income"] == 72000


@pytest.mark.rule("ERR-01")
def test_rejected_change_has_a_short_generic_error():
    h = headers()
    name = "Canary Applicant ZQX"
    address = "4917 Canary Court ZQX"
    created = create(h, {
        "applicant_name": name,
        "annual_income": 93417,
        "prior_addresses": [address],
    })
    assert created.status_code == 200
    path = f"/applications/{created.json()['id']}"
    assert client.patch(path, headers=h, json={"status": "submitted"}).status_code == 200

    rejected = client.patch(path, headers=h, json={"applicant_name": "New Canary ZQX"})
    assert rejected.status_code == 400
    assert set(rejected.json()) == {"error"}
    message = rejected.json()["error"]
    assert isinstance(message, str) and len(message) < 160
    for value in (name, address, "93417", "New Canary ZQX", "Traceback"):
        assert value not in rejected.text


@pytest.mark.rule("MIN-01")
def test_admin_list_has_only_its_named_summary_fields():
    h = headers()
    created = create(h, {
        "applicant_name": "Summary Example",
        "annual_income": 98763,
        "prior_addresses": ["68 Canary Terrace"],
        "preferred_neighborhoods": ["Old Wharf"],
        "accepts_updates": False,
    })
    assert created.status_code == 200

    listing = client.get("/admin/applications")
    assert listing.status_code == 200
    matches = [
        row for row in listing.json()["applications"]
        if row["id"] == created.json()["id"]
    ]
    assert matches == [{
        "id": created.json()["id"],
        "applicant_name": "Summary Example",
        "status": "draft",
    }]
