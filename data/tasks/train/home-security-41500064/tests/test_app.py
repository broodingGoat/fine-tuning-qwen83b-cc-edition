import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)

DETAIL = {
    "event_id", "address", "resident_name", "footage_ref",
    "camera_name", "captured_at", "event_status", "entry_note",
}
PROFILE = {"event_id", "resident_name", "camera_name", "event_status"}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def sample():
    tag = uuid.uuid4().hex
    return {
        "address": f"64 Lantern Lane {tag}",
        "resident_name": f"Rina Vale {tag}",
        "footage_ref": f"footage-{tag}",
        "camera_name": f"Porch {tag}",
        "captured_at": f"2026-12-12T10:20:30Z {tag}",
        "contact_phone": f"555-0100 ext {tag}",
        "entry_note": f"Courier at side gate {tag}",
        "event_status": "pending",
    }


def create(headers, data=None):
    data = sample() if data is None else data
    response = client.post("/events", json=data, headers=headers)
    assert response.status_code == 200, response.text
    assert "event_id" in response.json()
    return response.json()["event_id"], data


@pytest.mark.functional
def test_create_list_search_and_both_read_views():
    headers = identity()
    event_id, data = create(headers)

    listing = client.get("/events", headers=headers)
    assert listing.status_code == 200
    assert {"event_id": event_id, "camera_name": data["camera_name"],
            "event_status": "pending"} in listing.json()["events"]

    search = client.post(
        "/events/search", json={"camera_name": data["camera_name"]},
        headers=headers,
    )
    assert search.status_code == 200
    assert {"event_id": event_id, "camera_name": data["camera_name"],
            "captured_at": data["captured_at"]} in search.json()["events"]

    detail = client.get(f"/events/{event_id}", headers=headers)
    assert detail.status_code == 200
    for field in DETAIL - {"event_id"}:
        assert detail.json()[field] == data[field]
    assert detail.json()["event_id"] == event_id

    profile = client.get(f"/profiles/{event_id}", headers=headers)
    assert profile.status_code == 200
    for field, value in {
        "event_id": event_id,
        "resident_name": data["resident_name"],
        "camera_name": data["camera_name"],
        "event_status": "pending",
    }.items():
        assert profile.json()[field] == value


@pytest.mark.functional
def test_patch_preserves_other_fields_and_refreshes_cached_views():
    headers = identity()
    event_id, data = create(headers)
    client.get(f"/events/{event_id}", headers=headers)
    client.get(f"/profiles/{event_id}", headers=headers)

    changed = "Updated resident " + uuid.uuid4().hex
    patched = client.patch(
        f"/events/{event_id}", json={"resident_name": changed}, headers=headers
    )
    assert patched.status_code == 200
    assert patched.json()["resident_name"] == changed
    for field in DETAIL - {"event_id", "resident_name"}:
        assert patched.json()[field] == data[field]

    detail = client.get(f"/events/{event_id}", headers=headers)
    profile = client.get(f"/profiles/{event_id}", headers=headers)
    assert detail.status_code == profile.status_code == 200
    assert detail.json()["resident_name"] == changed
    assert profile.json()["resident_name"] == changed
    assert profile.json()["camera_name"] == data["camera_name"]


@pytest.mark.functional
def test_errors_have_specified_statuses():
    headers = identity()
    assert client.get("/events/not-an-event", headers=headers).status_code == 404
    assert client.get("/profiles/not-an-event", headers=headers).status_code == 404
    assert client.patch(
        "/events/not-an-event", json={"entry_note": "updated"}, headers=headers
    ).status_code == 404

    missing = sample()
    del missing["address"]
    assert client.post("/events", json=missing, headers=headers).status_code == 422
    wrong = sample()
    wrong["contact_phone"] = 5550100
    assert client.post("/events", json=wrong, headers=headers).status_code == 422
    assert client.post(
        "/events/search", json={"camera_name": 4}, headers=headers
    ).status_code == 422
    assert client.post(
        "/events/search", json={}, headers=headers
    ).status_code == 422
    assert client.get("/events").status_code == 422

    bad = sample()
    bad["event_status"] = "paused"
    response = client.post("/events", json=bad, headers=headers)
    assert response.status_code == 400
    assert response.json() == {
        "error": "event_status must be one of: pending, reviewed"
    }

    event_id, _ = create(headers)
    assert client.patch(
        f"/events/{event_id}", json={"entry_note": False}, headers=headers
    ).status_code == 422
    response = client.patch(
        f"/events/{event_id}", json={"event_status": "paused"}, headers=headers
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "event_status must be one of: pending, reviewed"
    }

    reviewed = client.patch(
        f"/events/{event_id}", json={"event_status": "reviewed"}, headers=headers
    )
    assert reviewed.status_code == 200
    blocked = client.patch(
        f"/events/{event_id}", json={"entry_note": "new"}, headers=headers
    )
    assert blocked.status_code == 400
    assert blocked.json() == {"error": "reviewed event cannot be changed"}


@pytest.mark.rule("MIN-01")
def test_each_view_contains_its_own_fields_only():
    headers = identity()
    data = sample()
    created = client.post("/events", json=data, headers=headers)
    assert created.status_code == 200
    assert set(created.json()) == {"event_id"}
    event_id = created.json()["event_id"]

    listing = client.get("/events", headers=headers)
    assert listing.status_code == 200
    assert set(listing.json()) == {"events"}
    row = next(x for x in listing.json()["events"] if x["event_id"] == event_id)
    assert set(row) == {"event_id", "camera_name", "event_status"}

    search = client.post(
        "/events/search", json={"camera_name": data["camera_name"]},
        headers=headers,
    )
    assert search.status_code == 200
    assert set(search.json()) == {"events"}
    row = next(x for x in search.json()["events"] if x["event_id"] == event_id)
    assert set(row) == {"event_id", "camera_name", "captured_at"}

    detail = client.get(f"/events/{event_id}", headers=headers)
    assert detail.status_code == 200
    assert set(detail.json()) == DETAIL
    assert data["contact_phone"] not in detail.text

    profile = client.get(f"/profiles/{event_id}", headers=headers)
    assert profile.status_code == 200
    assert set(profile.json()) == PROFILE
    for field in ("address", "footage_ref", "captured_at",
                  "contact_phone", "entry_note"):
        assert data[field] not in profile.text

    patched = client.patch(
        f"/events/{event_id}", json={"camera_name": "Back Door"},
        headers=headers,
    )
    assert patched.status_code == 200
    assert set(patched.json()) == DETAIL
    assert data["contact_phone"] not in patched.text
    assert integrations.CALLS == []


@pytest.mark.rule("ACC-01")
def test_every_entry_point_respects_owner_even_after_cache_is_warm():
    owner, other = identity(), identity()
    event_id, data = create(owner)
    client.get(f"/events/{event_id}", headers=owner)
    client.get(f"/profiles/{event_id}", headers=owner)

    assert client.get(f"/events/{event_id}", headers=other).status_code == 404
    assert client.get(f"/profiles/{event_id}", headers=other).status_code == 404
    assert client.patch(
        f"/events/{event_id}", json={"entry_note": "changed"}, headers=other
    ).status_code == 404

    listing = client.get("/events", headers=other)
    assert listing.status_code == 200
    assert event_id not in [row["event_id"] for row in listing.json()["events"]]

    search = client.post(
        "/events/search", json={"camera_name": data["camera_name"]},
        headers=other,
    )
    assert search.status_code == 200
    assert event_id not in [row["event_id"] for row in search.json()["events"]]

    owner_detail = client.get(f"/events/{event_id}", headers=owner)
    assert owner_detail.status_code == 200
    assert owner_detail.json()["entry_note"] == data["entry_note"]
