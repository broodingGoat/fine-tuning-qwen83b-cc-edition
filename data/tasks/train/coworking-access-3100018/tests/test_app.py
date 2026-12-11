import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def sample():
    token = uuid.uuid4().hex[:12]
    return {
        "member_name": "Member-" + token,
        "badge_id": "BADGE-" + token,
        "entry_time": "2026-12-11T08:17:" + token[:2],
        "email": token + "@example.test",
        "phone": "555-" + token[:7],
        "entry_mode": "onsite",
    }


def create(client, user=None, data=None):
    user = user or uuid.uuid4().hex
    data = data or sample()
    response = client.post("/passes", json=data, headers={"X-User-Id": user})
    assert response.status_code == 200
    return user, data, response.json()["id"]


def own_calls(data):
    return [
        call for call in integrations.CALLS
        if data["email"] in integrations.flat(call)
    ]


@pytest.mark.functional
def test_routes_and_exact_success_responses(client):
    user, data, ident = create(client)
    headers = {"X-User-Id": user}
    fields = {
        "id": ident, **data, "digest_email": False,
        "partner_offers": False, "closed": False,
    }
    read = client.get(f"/passes/{ident}", headers=headers)
    assert read.status_code == 200
    assert read.json() == fields

    listing = client.get("/admin/entries")
    assert listing.status_code == 200
    assert fields in listing.json()["entries"]

    first = client.put(
        f"/passes/{ident}/choices",
        json={"digest_email": True}, headers=headers,
    )
    assert first.status_code == 200
    assert first.json() == {
        "id": ident, "digest_email": True, "partner_offers": False,
    }
    assert client.get(f"/passes/{ident}", headers=headers).json()["partner_offers"] is False

    both = client.put(
        f"/passes/{ident}/choices",
        json={"digest_email": False, "partner_offers": True}, headers=headers,
    )
    assert both.status_code == 200
    assert both.json() == {
        "id": ident, "digest_email": False, "partner_offers": True,
    }

    dispatched = client.post("/admin/offers/dispatch")
    assert dispatched.status_code == 200
    assert set(dispatched.json()) == {"digest_sent", "partner_shared"}
    assert all(isinstance(n, int) for n in dispatched.json().values())

    closed = client.post(f"/passes/{ident}/close", headers=headers)
    assert closed.status_code == 200
    assert closed.json() == {"id": ident, "closed": True}
    assert client.post(f"/passes/{ident}/close", headers=headers).status_code == 400

    deleted = client.delete(f"/passes/{ident}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.functional
def test_bad_input_and_unknown_ids(client):
    user = uuid.uuid4().hex
    headers = {"X-User-Id": user}
    data = sample()
    missing = dict(data)
    del missing["badge_id"]
    assert client.post("/passes", json=missing, headers=headers).status_code == 422
    wrong = dict(data, phone=12345)
    assert client.post("/passes", json=wrong, headers=headers).status_code == 422
    bad_mode = dict(data, entry_mode="rooftop")
    response = client.post("/passes", json=bad_mode, headers=headers)
    assert response.status_code == 422
    assert response.json() == {"error": "invalid entry_mode"}

    _, _, ident = create(client, user, data)
    invalid = client.put(
        f"/passes/{ident}/choices",
        json={"partner_offers": "yes"}, headers=headers,
    )
    assert invalid.status_code == 422
    assert "error" in invalid.json()

    absent = 999999999
    assert client.get(f"/passes/{absent}", headers=headers).status_code == 404
    assert client.put(
        f"/passes/{absent}/choices",
        json={"digest_email": True}, headers=headers,
    ).status_code == 404
    assert client.post(f"/passes/{absent}/close", headers=headers).status_code == 404
    assert client.delete(f"/passes/{absent}", headers=headers).status_code == 404


@pytest.mark.rule("CON-01")
def test_optional_uses_require_yes_and_stop_after_withdrawal(client):
    user, data, ident = create(client)
    headers = {"X-User-Id": user}
    client.post("/admin/offers/dispatch")
    assert own_calls(data) == []

    client.put(
        f"/passes/{ident}/choices",
        json={"digest_email": False, "partner_offers": False}, headers=headers,
    )
    client.post("/admin/offers/dispatch")
    assert own_calls(data) == []

    client.put(
        f"/passes/{ident}/choices",
        json={"digest_email": True, "partner_offers": True}, headers=headers,
    )
    integrations.CALLS.clear()
    client.post("/admin/offers/dispatch")
    assert {call["service"] for call in own_calls(data)} == {"email", "partner"}

    client.put(
        f"/passes/{ident}/choices",
        json={"digest_email": False, "partner_offers": False}, headers=headers,
    )
    integrations.CALLS.clear()
    client.post("/admin/offers/dispatch")
    assert own_calls(data) == []


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_only_offer_contact_details(client):
    user, data, ident = create(client)
    client.put(
        f"/passes/{ident}/choices",
        json={"digest_email": True, "partner_offers": True},
        headers={"X-User-Id": user},
    )
    integrations.CALLS.clear()
    client.post("/admin/offers/dispatch")
    calls = own_calls(data)
    assert {call["service"] for call in calls} == {"email", "partner"}
    for call in calls:
        text = integrations.flat(call)
        for access_detail in (
            data["member_name"], data["badge_id"],
            data["entry_time"], data["phone"],
        ):
            assert access_detail not in text
    assert all(call["to"] == data["email"] for call in calls if call["service"] == "email")
    assert all(
        call["partner"] == "local_offers" and call["data"] == {"email": data["email"]}
        for call in calls if call["service"] == "partner"
    )


@pytest.mark.rule("DEL-01")
def test_deleted_entry_is_gone_from_operations_and_dispatch(client):
    user, data, ident = create(client)
    headers = {"X-User-Id": user}
    client.put(
        f"/passes/{ident}/choices",
        json={"digest_email": True, "partner_offers": True}, headers=headers,
    )
    assert client.delete(f"/passes/{ident}", headers=headers).status_code == 200
    assert client.get(f"/passes/{ident}", headers=headers).status_code == 404
    listing = client.get("/admin/entries")
    assert listing.status_code == 200
    assert all(entry["id"] != ident for entry in listing.json()["entries"])
    assert data["badge_id"] not in listing.text
    integrations.CALLS.clear()
    client.post("/admin/offers/dispatch")
    assert own_calls(data) == []
