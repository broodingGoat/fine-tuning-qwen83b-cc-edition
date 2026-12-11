import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
numbers = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def new_account(**changes):
    n = next(numbers)
    user = f"billing-user-{n}"
    data = {
        "holder_name": f"Example Holder {n}",
        "billing_email": f"holder{n}@example.test",
        "outage_phone": f"555-010-{n:04d}",
        "service_address": f"{n} Example Quay",
        "city": "Sampleford",
        "meter_access_note": f"Use side gate marker-{n}",
        "service_type": "electric",
        "usage_units": 240,
    }
    data.update(changes)
    response = client.post("/me/accounts", json=data, headers=headers(user))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return user, response.json()["id"], data


@pytest.mark.functional
def test_every_route_success_and_status_codes():
    user, account_id, data = new_account()
    expected = {
        "id": account_id,
        "holder_name": data["holder_name"],
        "city": data["city"],
        "service_type": "electric",
        "usage_units": 240,
    }
    detail = client.get(f"/me/accounts/{account_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == expected

    listing = client.get("/admin/accounts")
    assert listing.status_code == 200
    assert expected in listing.json()["accounts"]

    preference = client.put(
        f"/me/accounts/{account_id}/preferences",
        json={"partner_offers": True},
        headers=headers(user),
    )
    assert preference.status_code == 200
    assert preference.json() == {"account_id": account_id, "partner_offers": True}

    offer = client.post(f"/admin/accounts/{account_id}/partner-offer")
    assert offer.status_code == 200
    assert offer.json() == {"account_id": account_id, "shared": True}
    assert any(c["partner"] == "MeterMate" for c in integrations.calls("partner"))

    deleted = client.delete(f"/me/accounts/{account_id}", headers=headers(user))
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"/me/accounts/{account_id}", headers=headers(user)).status_code == 404


@pytest.mark.functional
def test_unknown_ids_and_account_scope():
    user, account_id, _ = new_account()
    missing = account_id + 1_000_000
    assert client.get(f"/me/accounts/{missing}", headers=headers(user)).status_code == 404
    assert client.put(
        f"/me/accounts/{missing}/preferences",
        json={"partner_offers": True},
        headers=headers(user),
    ).status_code == 404
    assert client.delete(f"/me/accounts/{missing}", headers=headers(user)).status_code == 404
    assert client.post(f"/admin/accounts/{missing}/partner-offer").status_code == 404
    assert client.get(
        f"/me/accounts/{account_id}", headers=headers("different-billing-user")
    ).status_code == 404


@pytest.mark.functional
def test_bad_input_and_restricted_value():
    user = f"billing-user-{next(numbers)}"
    response = client.post(
        "/me/accounts", json={"holder_name": "Incomplete"}, headers=headers(user)
    )
    assert response.status_code == 400
    assert isinstance(response.json()["error"], str)

    owner, account_id, data = new_account()
    invalid = dict(data, service_type="steam")
    response = client.post("/me/accounts", json=invalid, headers=headers(user))
    assert response.status_code == 400
    assert response.json() == {"error": "service_type must be one of: electric, water"}

    response = client.put(
        f"/me/accounts/{account_id}/preferences",
        json={"partner_offers": "yes"},
        headers=headers(owner),
    )
    assert response.status_code == 400
    assert isinstance(response.json()["error"], str)
    assert client.get(f"/me/accounts/{account_id}").status_code == 400


@pytest.mark.functional
def test_offer_requires_recorded_usage():
    user, account_id, _ = new_account(usage_units=0)
    assert client.put(
        f"/me/accounts/{account_id}/preferences",
        json={"partner_offers": True},
        headers=headers(user),
    ).status_code == 200
    offer = client.post(f"/admin/accounts/{account_id}/partner-offer")
    assert offer.status_code == 400
    assert offer.json() == {"error": "usage not available"}


@pytest.mark.rule("CON-01")
def test_offer_needs_yes_and_withdrawal_takes_effect_immediately():
    user, account_id, _ = new_account()
    integrations.CALLS.clear()

    assert client.post(f"/admin/accounts/{account_id}/partner-offer").json() == {
        "account_id": account_id, "shared": False
    }
    assert integrations.calls("partner") == []

    assert client.put(
        f"/me/accounts/{account_id}/preferences",
        json={"partner_offers": False},
        headers=headers(user),
    ).status_code == 200
    assert client.post(f"/admin/accounts/{account_id}/partner-offer").json()["shared"] is False
    assert integrations.calls("partner") == []

    assert client.put(
        f"/me/accounts/{account_id}/preferences",
        json={"partner_offers": True},
        headers=headers(user),
    ).status_code == 200
    assert client.post(f"/admin/accounts/{account_id}/partner-offer").json()["shared"] is True
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        f"/me/accounts/{account_id}/preferences",
        json={"partner_offers": False},
        headers=headers(user),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post(f"/admin/accounts/{account_id}/partner-offer").json()["shared"] is False
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_data_for_their_jobs():
    user, account_id, data = new_account()
    assert client.put(
        f"/me/accounts/{account_id}/preferences",
        json={"partner_offers": True},
        headers=headers(user),
    ).status_code == 200
    assert client.post(f"/admin/accounts/{account_id}/partner-offer").status_code == 200

    unrelated = (
        data["holder_name"],
        data["billing_email"],
        data["outage_phone"],
        data["service_address"],
        data["meter_access_note"],
    )
    assert integrations.calls("analytics")
    for call in integrations.CALLS:
        text = integrations.flat(call)
        assert all(value not in text for value in unrelated)
        if call["service"] == "analytics":
            assert data["city"] not in text
    partner_calls = integrations.calls("partner")
    assert partner_calls
    for call in partner_calls:
        assert call["partner"] == "MeterMate"
        assert set(call["data"]) <= {"city", "service_type", "usage_units"}
        assert call["data"]["city"] == data["city"]
        assert call["data"]["usage_units"] == data["usage_units"]


@pytest.mark.rule("DEL-01")
def test_deleted_account_disappears_from_all_account_routes():
    user, account_id, data = new_account()
    assert client.delete(f"/me/accounts/{account_id}", headers=headers(user)).status_code == 204
    assert client.get(f"/me/accounts/{account_id}", headers=headers(user)).status_code == 404
    assert client.post(f"/admin/accounts/{account_id}/partner-offer").status_code == 404

    listing = client.get("/admin/accounts")
    assert listing.status_code == 200
    assert all(row["id"] != account_id for row in listing.json()["accounts"])
    assert data["holder_name"] not in listing.text
    assert data["service_address"] not in listing.text
