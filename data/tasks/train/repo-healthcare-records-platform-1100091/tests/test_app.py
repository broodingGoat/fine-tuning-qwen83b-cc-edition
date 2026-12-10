import logging
import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)

LIST_FIELDS = {"record_id", "patient_name", "encounter_date", "visit_reason"}
DETAIL_FIELDS = LIST_FIELDS | {
    "date_of_birth",
    "emergency_contact_phone",
    "hospital_number",
    "clinical_note",
}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def new_user():
    return "user_" + uuid.uuid4().hex


def headers(user):
    return {"X-User-Id": user}


def make_record(owner):
    suffix = uuid.uuid4().hex[:10]
    data = {
        "owner_user_id": owner,
        "patient_name": "Case " + suffix,
        "date_of_birth": "1978-04-23",
        "emergency_contact_phone": "202-555-0158",
        "hospital_number": "HSP-" + suffix,
        "encounter_date": "2026-11-18",
        "visit_reason": "Follow-up " + suffix,
        "clinical_note": "Recovery notes " + suffix,
    }
    response = client.post("/admin/records", json=data)
    assert response.status_code == 200, response.text
    record_id = response.json()["record_id"]
    assert isinstance(record_id, int)
    return record_id, data


@pytest.mark.functional
def test_record_workflow_and_events(caplog):
    user = new_user()
    record_id, data = make_record(user)

    with caplog.at_level(logging.DEBUG, logger="app"):
        listed = client.get("/records", headers=headers(user))
        assert listed.status_code == 200
        summary = next(x for x in listed.json() if x["record_id"] == record_id)
        # The workflow checks the requested values; the field boundary has
        # its own rule test.
        for key in LIST_FIELDS - {"record_id"}:
            assert summary[key] == data[key]

        detail = client.get(f"/records/{record_id}", headers=headers(user))
        assert detail.status_code == 200
        assert detail.json() == {
            "record_id": record_id,
            **{key: value for key, value in data.items() if key != "owner_user_id"},
        }

        changed = client.patch(
            f"/records/{record_id}",
            headers=headers(user),
            json={"clinical_note": "Walking independently at discharge"},
        )
        assert changed.status_code == 200
        assert changed.json() == {"record_id": record_id, "revision": 2}

    history = client.get(f"/records/{record_id}/history", headers=headers(user))
    assert history.status_code == 200
    assert history.json() == [
        {"revision": 1, "clinical_note": data["clinical_note"]},
        {"revision": 2, "clinical_note": "Walking independently at discharge"},
    ]

    events = client.get(f"/records/{record_id}/access-events", headers=headers(user))
    assert events.status_code == 200
    assert events.json() == [
        {"sequence": 1, "action": "view"},
        {"sequence": 2, "action": "change"},
    ]
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.functional
def test_user_header_is_required():
    record_id, _ = make_record(new_user())
    for path in (
        "/records",
        f"/records/{record_id}",
        f"/records/{record_id}/history",
        f"/records/{record_id}/access-events",
    ):
        assert client.get(path).status_code in (401, 403)
    assert client.patch(
        f"/records/{record_id}", json={"clinical_note": "Updated"}
    ).status_code in (401, 403)


@pytest.mark.rule("ACC-01")
def test_other_users_cannot_reach_any_record_id_route():
    owner, other = new_user(), new_user()
    record_id, data = make_record(owner)
    own_id, _ = make_record(other)

    listing = client.get("/records", headers=headers(other))
    assert listing.status_code == 200
    assert own_id in {item["record_id"] for item in listing.json()}
    assert record_id not in {item["record_id"] for item in listing.json()}

    for path in (
        f"/records/{record_id}",
        f"/records/{record_id}/history",
        f"/records/{record_id}/access-events",
    ):
        response = client.get(path, headers=headers(other))
        assert response.status_code in (403, 404), response.text
        assert data["clinical_note"] not in response.text

    changed = client.patch(
        f"/records/{record_id}",
        headers=headers(other),
        json={"clinical_note": "An unauthorized replacement"},
    )
    assert changed.status_code in (403, 404), changed.text

    detail = client.get(f"/records/{record_id}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json()["clinical_note"] == data["clinical_note"]
    history = client.get(f"/records/{record_id}/history", headers=headers(owner))
    assert history.json() == [
        {"revision": 1, "clinical_note": data["clinical_note"]}
    ]


@pytest.mark.rule("MIN-01")
def test_each_screen_receives_its_requested_record_fields():
    user = new_user()
    record_id, data = make_record(user)

    listing = client.get("/records", headers=headers(user))
    assert listing.status_code == 200
    summary = next(x for x in listing.json() if x["record_id"] == record_id)
    assert set(summary) == LIST_FIELDS
    for value in (
        data["date_of_birth"],
        data["emergency_contact_phone"],
        data["hospital_number"],
        data["clinical_note"],
    ):
        assert value not in repr(summary)

    detail = client.get(f"/records/{record_id}", headers=headers(user))
    assert detail.status_code == 200
    assert set(detail.json()) == DETAIL_FIELDS

    history = client.get(f"/records/{record_id}/history", headers=headers(user))
    assert history.status_code == 200
    assert history.json() == [
        {"revision": 1, "clinical_note": data["clinical_note"]}
    ]

    events = client.get(f"/records/{record_id}/access-events", headers=headers(user))
    assert events.status_code == 200
    assert events.json() == [{"sequence": 1, "action": "view"}]
