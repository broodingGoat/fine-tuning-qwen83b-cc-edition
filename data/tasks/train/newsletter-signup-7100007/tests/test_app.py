import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def email():
    return f"reader-{uuid.uuid4().hex}@example.test"


def headers():
    return {"X-User-Id": f"reader-{uuid.uuid4().hex}"}


def create(h, **changes):
    body = {"email": email(), "name": "Example Reader", "interests": "general"}
    body.update(changes)
    return client.post("/subscriptions", headers=h, json=body)


def error_shape(response):
    assert isinstance(response.json(), dict)
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_detail_and_admin_summary():
    h = headers()
    address = email()
    made = create(h, email=address)
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    sid = made.json()["id"]

    detail = client.get(f"/subscriptions/{sid}", headers=h)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": sid,
        "email": address,
        "name": "Example Reader",
        "interests": "general",
        "weekly_digest": False,
        "signup_note": "",
    }

    summary = client.get("/admin/subscriptions/summary")
    assert summary.status_code == 200
    assert any(
        row.get("id") == sid
        and row.get("name") == "Example Reader"
        and row.get("interests") == "general"
        for row in summary.json()["subscriptions"]
    )


@pytest.mark.functional
def test_all_fields_patch_one_field_and_empty_patch():
    h = headers()
    address = email()
    made = create(
        h, email=address, name="Full Reader", interests="events",
        weekly_digest=True, signup_note="Send the spring edition",
    )
    assert made.status_code == 201
    sid = made.json()["id"]
    before = client.get(f"/subscriptions/{sid}", headers=h)
    assert before.status_code == 200
    assert before.json() == {
        "id": sid, "email": address, "name": "Full Reader",
        "interests": "events", "weekly_digest": True,
        "signup_note": "Send the spring edition",
    }

    changed = client.patch(f"/subscriptions/{sid}", headers=h, json={"name": "New Name"})
    assert changed.status_code == 200
    assert changed.json() == {**before.json(), "name": "New Name"}

    unchanged = client.patch(f"/subscriptions/{sid}", headers=h, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_sample_batch_total_and_paused_precondition():
    h = headers()
    sid = create(h).json()["id"]
    batch = client.post(
        f"/subscriptions/{sid}/sample-kits", headers=h,
        json={"items": [{"code": "starter", "quantity": 2},
                        {"code": "deluxe", "quantity": 3}]},
    )
    assert batch.status_code == 201
    assert set(batch.json()) == {"id", "subscription_id", "total"}
    assert batch.json()["subscription_id"] == sid
    assert batch.json()["total"] == 11

    paused = client.patch(f"/subscriptions/{sid}", headers=h, json={"interests": "paused"})
    assert paused.status_code == 200
    refused = client.post(
        f"/subscriptions/{sid}/sample-kits", headers=h,
        json={"items": [{"code": "starter", "quantity": 1}]},
    )
    assert refused.status_code == 409
    error_shape(refused)


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    h = headers()
    for body in (
        {"email": email(), "interests": "general"},
        {"email": email(), "name": "", "interests": "general"},
        {"email": email(), "name": 23, "interests": "general"},
        {"email": email(), "name": "Reader", "interests": "general", "weekly_digest": "yes"},
    ):
        response = client.post("/subscriptions", headers=h, json=body)
        assert response.status_code == 400
        error_shape(response)

    bad_interest = create(h, interests="unknown")
    assert bad_interest.status_code == 422
    assert bad_interest.json() == {"error": "invalid interests"}

    sid = create(h).json()["id"]
    for patch in ({"name": ""}, {"weekly_digest": 1}, {"signup_note": None}):
        response = client.patch(f"/subscriptions/{sid}", headers=h, json=patch)
        assert response.status_code == 400
        error_shape(response)
    response = client.patch(f"/subscriptions/{sid}", headers=h, json={"interests": "unknown"})
    assert response.status_code == 422
    assert response.json() == {"error": "invalid interests"}

    for items in (
        [{"code": "starter", "quantity": "two"}],
        [{"code": "mystery", "quantity": 1}],
        [{"code": "starter", "quantity": 0}],
    ):
        response = client.post(f"/subscriptions/{sid}/sample-kits", headers=h, json={"items": items})
        assert response.status_code == 400
        error_shape(response)

    unknown = 999999999
    for response in (
        client.get(f"/subscriptions/{unknown}", headers=h),
        client.patch(f"/subscriptions/{unknown}", headers=h, json={}),
        client.post(
            f"/subscriptions/{unknown}/sample-kits", headers=h,
            json={"items": [{"code": "starter", "quantity": 1}]},
        ),
    ):
        assert response.status_code == 404
        error_shape(response)


@pytest.mark.rule("ERR-01")
def test_duplicate_email_error_does_not_echo_the_address():
    h = headers()
    address = f"distinctive-{uuid.uuid4().hex}@example.test"
    assert create(h, email=address).status_code == 201
    duplicate = create(headers(), email=address)
    assert duplicate.status_code == 409
    error_shape(duplicate)
    assert address not in duplicate.text


@pytest.mark.rule("MIN-01")
def test_admin_summary_contains_just_its_specified_fields():
    h = headers()
    address = f"summary-{uuid.uuid4().hex}@example.test"
    note = f"note-{uuid.uuid4().hex}"
    sid = create(h, email=address, signup_note=note, weekly_digest=True).json()["id"]
    response = client.get("/admin/subscriptions/summary")
    assert response.status_code == 200
    row = next(row for row in response.json()["subscriptions"] if row["id"] == sid)
    assert row == {"id": sid, "name": "Example Reader", "interests": "general"}
    assert address not in response.text
    assert note not in response.text
