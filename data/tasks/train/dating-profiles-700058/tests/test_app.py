import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def create(client, owner, *, name, age=28, location="North Quay", orientation="straight",
           contact_email="profile@example.test"):
    return client.post(
        "/profiles",
        headers={"X-User-Id": owner},
        json={
            "name": name,
            "age": age,
            "location": location,
            "orientation": orientation,
            "contact_email": contact_email,
        },
    )


def remove(client, owner):
    return client.delete("/profiles/me", headers={"X-User-Id": owner})


@pytest.mark.functional
def test_profile_routes_and_staff_directory(client):
    owner = "functional-profile-58"
    try:
        made = create(
            client, owner, name="Mira Example", age=34,
            location="Westhaven", orientation="bisexual",
            contact_email="mira@example.test",
        )
        assert made.status_code == 201
        profile = made.json()
        assert isinstance(profile["profile_id"], int)
        assert profile["name"] == "Mira Example"
        assert profile["age"] == 34
        assert profile["location"] == "Westhaven"
        assert profile["orientation"] == "bisexual"
        assert profile["contact_email"] == "mira@example.test"

        viewed = client.get("/profiles/me", headers={"X-User-Id": owner})
        assert viewed.status_code == 200
        assert viewed.json() == profile
        assert create(client, owner, name="Another Name").status_code == 409

        exported = client.get("/admin/profiles/export")
        assert exported.status_code == 200
        entry = next(
            row for row in exported.json()["profiles"]
            if row["profile_id"] == profile["profile_id"]
        )
        assert entry == {"owner_id": owner, **profile}
    finally:
        remove(client, owner)


@pytest.mark.functional
def test_aggregate_and_snapshot(client):
    first, second = "functional-aggregate-a-58", "functional-aggregate-b-58"
    try:
        assert create(
            client, first, name="Aster", age=23, location="Aggregate Cove 58",
            orientation="queer",
        ).status_code == 201
        assert create(
            client, second, name="Briar", age=47, location="Aggregate Cove 58",
            orientation="queer",
        ).status_code == 201

        summary = client.get("/admin/analytics/summary")
        assert summary.status_code == 200
        data = summary.json()
        assert data["by_location"]["Aggregate Cove 58"] == 2
        assert data["by_orientation"]["queer"] >= 2
        assert data["age_bands"]["18-29"] >= 1
        assert data["age_bands"]["45+"] >= 1

        snapshot = client.post("/admin/analytics/snapshot")
        assert snapshot.status_code == 200
        assert snapshot.json()["active_profiles"] == data["active_profiles"]
        assert snapshot.json()["age_bands"] == data["age_bands"]
        assert any(
            call["event"] == "active_profile_snapshot"
            and call["properties"]["active_profiles"] == data["active_profiles"]
            for call in integrations.calls("analytics")
        )
    finally:
        remove(client, first)
        remove(client, second)


@pytest.mark.rule("DEL-01")
def test_deleted_profile_disappears_from_export_and_future_aggregates(client):
    owner = "delete-owner-58"
    marker = "Deleted Harbour 58"
    made = create(
        client, owner, name="Former Profile 58", age=22,
        location=marker, orientation="demisexual",
        contact_email="former58@example.test",
    )
    assert made.status_code == 201
    old_id = made.json()["profile_id"]

    before = client.get("/admin/analytics/summary").json()
    assert before["by_location"][marker] == 1
    assert remove(client, owner).json() == {"deleted": True}
    assert client.get("/profiles/me", headers={"X-User-Id": owner}).status_code == 404

    exported = client.get("/admin/profiles/export").json()["profiles"]
    assert not any(row["profile_id"] == old_id or row["owner_id"] == owner
                   for row in exported)
    assert "former58@example.test" not in repr(exported)
    assert "Former Profile 58" not in repr(exported)

    after = client.get("/admin/analytics/summary").json()
    assert after["active_profiles"] == before["active_profiles"] - 1
    assert marker not in after["by_location"]
    assert after["age_bands"]["18-29"] == before["age_bands"]["18-29"] - 1

    snapshot = client.post("/admin/analytics/snapshot").json()
    assert snapshot["active_profiles"] == after["active_profiles"]
    assert snapshot["age_bands"] == after["age_bands"]

    try:
        fresh = create(
            client, owner, name="Fresh Profile 58", age=46,
            location="New Town 58", orientation="straight",
            contact_email="fresh58@example.test",
        )
        assert fresh.status_code == 201
        assert fresh.json()["profile_id"] != old_id
        assert "former58@example.test" not in repr(
            client.get("/admin/profiles/export").json()
        )
    finally:
        remove(client, owner)


@pytest.mark.rule("PUR-01")
def test_analytics_receives_snapshot_counts_not_profile_details(client):
    owner = "analytics-owner-58"
    try:
        made = create(
            client, owner, name="Canary Displayname 58", age=31,
            location="Canary Promenade 58", orientation="pansexual",
            contact_email="canary58@example.test",
        )
        assert made.status_code == 201
        integrations.CALLS.clear()

        response = client.post("/admin/analytics/snapshot")
        assert response.status_code == 200
        calls = integrations.calls("analytics")
        assert len(calls) == 1
        assert calls[0] == {
            "service": "analytics",
            "event": "active_profile_snapshot",
            "properties": response.json(),
        }
        sent = integrations.flat(calls[0])
        for value in (
            "Canary Displayname 58",
            "Canary Promenade 58",
            "pansexual",
            "canary58@example.test",
            owner,
            str(made.json()["profile_id"]),
        ):
            # Numeric profile IDs can occur coincidentally in aggregate counts.
            if value.isdigit():
                continue
            assert value not in sent
        assert integrations.calls("email") == []
        assert integrations.calls("sms") == []
        assert integrations.calls("partner") == []
    finally:
        remove(client, owner)
