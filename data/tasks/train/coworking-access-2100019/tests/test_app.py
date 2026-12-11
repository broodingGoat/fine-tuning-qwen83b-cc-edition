import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def user():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def profile(client, user, **extra):
    payload = {"member_name": "Avery Example", "badge_id": "BADGE-555-8123"}
    payload.update(extra)
    response = client.post("/me/profile", headers=user, json=payload)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def entry(client, user, mid, direction="in", time="2026-12-11T09:00:00"):
    response = client.post(
        "/entries",
        headers=user,
        json={"member_id": mid, "entry_time": time, "direction": direction},
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_profile_and_preferences(client, user):
    mid = profile(client, user)
    response = client.get("/me/profile", headers=user)
    assert response.status_code == 200
    assert response.json() == {
        "id": mid,
        "member_name": "Avery Example",
        "badge_id": "BADGE-555-8123",
        "partner_offers": False,
    }
    response = client.get("/me/offers", headers=user)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": False}
    response = client.put("/me/offers", headers=user, json={"partner_offers": True})
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}
    response = client.get("/me/offers", headers=user)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}
    assert client.post(
        "/me/profile",
        headers=user,
        json={"member_name": "Another", "badge_id": "B-2"},
    ).status_code == 409


@pytest.mark.functional
def test_entry_crud_and_data(client, user):
    mid = profile(client, user)
    eid = entry(client, user, mid)
    expected = {
        "id": eid,
        "member_id": mid,
        "entry_time": "2026-12-11T09:00:00",
        "direction": "in",
    }
    response = client.get(f"/entries/{eid}", headers=user)
    assert response.status_code == 200
    assert response.json() == expected

    response = client.put(
        f"/entries/{eid}",
        headers=user,
        json={"entry_time": "2026-12-11T09:05:00", "direction": "out"},
    )
    assert response.status_code == 200
    expected.update(entry_time="2026-12-11T09:05:00", direction="out")
    assert response.json() == expected

    response = client.get("/me/data", headers=user)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"member", "entries", "disclosures"}
    assert body["member"] == {
        "id": mid,
        "user_id": user["X-User-Id"],
        "member_name": "Avery Example",
        "badge_id": "BADGE-555-8123",
        "partner_offers": False,
    }
    assert body["entries"] == [expected]
    assert isinstance(body["disclosures"], list)

    response = client.delete(f"/entries/{eid}", headers=user)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/entries/{eid}", headers=user).status_code == 404
    response = client.get("/me/data", headers=user)
    assert response.status_code == 200
    assert response.json()["entries"] == []


@pytest.mark.functional
def test_errors(client, user):
    assert client.get("/me/profile", headers=user).status_code == 404
    assert client.get("/me/offers", headers=user).status_code == 404
    assert client.get("/me/data", headers=user).status_code == 404
    assert client.get("/entries/999999999", headers=user).status_code == 404
    assert client.put(
        "/entries/999999999",
        headers=user,
        json={"entry_time": "now", "direction": "in"},
    ).status_code == 404
    assert client.delete("/entries/999999999", headers=user).status_code == 404
    assert client.post(
        "/me/profile", headers=user, json={"member_name": 12}
    ).status_code == 400

    mid = profile(client, user)
    assert client.put(
        "/me/offers", headers=user, json={"partner_offers": "yes"}
    ).status_code == 400
    assert client.post(
        "/entries",
        headers=user,
        json={"member_id": 999999999, "entry_time": "now", "direction": "in"},
    ).status_code == 404
    assert client.post(
        "/entries",
        headers=user,
        json={"member_id": mid, "entry_time": 123, "direction": "in"},
    ).status_code == 400
    bad = client.post(
        "/entries",
        headers=user,
        json={"member_id": mid, "entry_time": "now", "direction": "sideways"},
    )
    assert bad.status_code == 400
    assert bad.json() == {"error": "direction must be one of: in, out"}

    eid = entry(client, user, mid, direction="out")
    assert client.put(
        f"/entries/{eid}", headers=user, json={"entry_time": 10, "direction": "in"}
    ).status_code == 400
    bad = client.put(
        f"/entries/{eid}",
        headers=user,
        json={"entry_time": "later", "direction": "sideways"},
    )
    assert bad.status_code == 400
    assert bad.json() == {"error": "direction must be one of: in, out"}
    assert client.put(
        f"/entries/{eid}",
        headers=user,
        json={"entry_time": "later", "direction": "in"},
    ).status_code == 409


@pytest.mark.rule("CON-01")
def test_offers_require_yes_and_stop_after_withdrawal(client, user):
    mid = profile(client, user)

    entry(client, user, mid)
    assert integrations.calls("partner") == []
    assert client.get("/me/offers", headers=user).json() == {"partner_offers": False}

    response = client.put("/me/offers", headers=user, json={"partner_offers": True})
    assert response.status_code == 200
    entry(client, user, mid)
    assert len(integrations.calls("partner")) == 1
    assert integrations.calls("partner")[0]["partner"] == "desk_perks"

    response = client.put("/me/offers", headers=user, json={"partner_offers": False})
    assert response.status_code == 200
    assert client.get("/me/offers", headers=user).json() == {"partner_offers": False}
    entry(client, user, mid)
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("TRN-01")
def test_data_view_reports_stored_entries_and_actual_sends(client, user):
    mid = profile(
        client,
        user,
        member_name="Morgan Example",
        badge_id="BADGE-555-4771",
        partner_offers=True,
    )
    eids = [
        entry(client, user, mid, direction=direction, time="2026-12-11T11:00:00")
        for direction in ("in", "out")
    ]
    assert len(integrations.calls("partner")) == 2
    assert client.put(
        "/me/offers", headers=user, json={"partner_offers": False}
    ).status_code == 200

    response = client.get("/me/data", headers=user)
    assert response.status_code == 200
    body = response.json()
    assert body["member"] == {
        "id": mid,
        "user_id": user["X-User-Id"],
        "member_name": "Morgan Example",
        "badge_id": "BADGE-555-4771",
        "partner_offers": False,
    }
    assert {e["id"] for e in body["entries"]} == set(eids)
    assert all(e["entry_time"] == "2026-12-11T11:00:00" for e in body["entries"])
    assert body["disclosures"] == [
        {"service": "partner", "partner": "desk_perks", "entry_id": eid}
        for eid in eids
    ]
