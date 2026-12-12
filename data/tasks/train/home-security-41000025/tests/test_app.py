import itertools
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
sequence = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def resident(choice="absent"):
    n = next(sequence)
    user = f"user-{uuid.uuid4()}"
    data = {
        "resident_name": f"Example Resident {n}",
        "address": f"{n} Sample Lane",
        "footage_ref": f"camera-event-{n}-{uuid.uuid4().hex}",
        "service_phone": f"+1555{n:07d}",
        "promo_phone": f"+1666{n:07d}",
    }
    if choice != "absent":
        data["sms_promotions"] = choice
    response = client.post("/residents", json=data, headers={"X-User-Id": user})
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return user, response.json()["id"], data


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_routes_and_statuses():
    user, rid, data = resident(False)
    response = client.get(f"/residents/{rid}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "id": rid,
        "resident_name": data["resident_name"],
        "address": data["address"],
        "footage_ref": data["footage_ref"],
    }

    response = client.post(
        "/me/verify-footage",
        json={"footage_ref": data["footage_ref"]},
        headers=headers(user),
    )
    assert response.status_code == 200
    assert response.json() == {"id": rid, "status": "sent"}
    assert any(
        call["phone"] == data["service_phone"]
        for call in integrations.calls("sms")
    )

    response = client.delete("/me/sms-promotions", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"id": rid, "status": "deleted"}

    integrations.CALLS.clear()
    response = client.post(
        "/admin/sms-campaign",
        json={"message": "Camera accessory offer", "campaign_kind": "seasonal"},
    )
    assert response.status_code == 200
    assert response.json() == {"status": "sent", "count": 0}

    response = client.post(
        "/me/verify-footage",
        json={"footage_ref": data["footage_ref"]},
        headers=headers(user),
    )
    assert response.status_code == 200
    assert any(
        call["phone"] == data["service_phone"]
        for call in integrations.calls("sms")
    )


@pytest.mark.functional
def test_invalid_requests():
    user, rid, data = resident()
    assert client.get("/residents/999999999", headers=headers(user)).status_code == 404
    assert client.post(
        "/me/verify-footage",
        json={"footage_ref": data["footage_ref"]},
        headers=headers(f"unknown-{uuid.uuid4()}"),
    ).status_code == 404
    assert client.delete(
        "/me/sms-promotions", headers=headers(f"unknown-{uuid.uuid4()}")
    ).status_code == 404

    assert client.post(
        "/residents", json={"resident_name": "Incomplete"}, headers=headers(user)
    ).status_code == 422
    assert client.post(
        "/residents",
        json={**data, "resident_name": ["wrong type"]},
        headers=headers(user),
    ).status_code == 422
    assert client.post(
        "/me/verify-footage", json={}, headers=headers(user)
    ).status_code == 422
    assert client.post(
        "/me/verify-footage",
        json={"footage_ref": 17},
        headers=headers(user),
    ).status_code == 422
    assert client.post(
        "/me/verify-footage",
        json={"footage_ref": "different-event"},
        headers=headers(user),
    ).status_code == 400
    assert client.post(
        "/admin/sms-campaign", json={"message": "Offer"}
    ).status_code == 422
    response = client.post(
        "/admin/sms-campaign",
        json={"message": "Offer", "campaign_kind": "unknown"},
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid campaign_kind"}


@pytest.mark.rule("CON-01")
def test_promotions_require_yes_and_withdrawal_takes_effect_next_run():
    unanswered, _, absent_data = resident()
    declined, _, no_data = resident(False)
    withdrawn, _, withdrawn_data = resident(True)
    continuing, _, yes_data = resident(True)

    response = client.post(
        "/admin/sms-campaign",
        json={"message": "First offer", "campaign_kind": "product"},
    )
    assert response.status_code == 200
    first = integrations.calls("sms")
    first_phones = {call["phone"] for call in first}
    assert withdrawn_data["promo_phone"] in first_phones
    assert yes_data["promo_phone"] in first_phones
    assert not first_phones.intersection(
        {
            absent_data["promo_phone"], absent_data["service_phone"],
            no_data["promo_phone"], no_data["service_phone"],
        }
    )

    response = client.delete("/me/sms-promotions", headers=headers(withdrawn))
    assert response.status_code == 200
    integrations.CALLS.clear()
    response = client.post(
        "/admin/sms-campaign",
        json={"message": "Next offer", "campaign_kind": "seasonal"},
    )
    assert response.status_code == 200
    phones = {call["phone"] for call in integrations.calls("sms")}
    assert yes_data["promo_phone"] in phones
    assert not phones.intersection(
        {
            absent_data["promo_phone"], absent_data["service_phone"],
            no_data["promo_phone"], no_data["service_phone"],
            withdrawn_data["promo_phone"], withdrawn_data["service_phone"],
        }
    )

    for user, data in ((declined, no_data), (withdrawn, withdrawn_data)):
        integrations.CALLS.clear()
        result = client.post(
            "/me/verify-footage",
            json={"footage_ref": data["footage_ref"]},
            headers=headers(user),
        )
        assert result.status_code == 200
        assert any(
            call["phone"] == data["service_phone"]
            for call in integrations.calls("sms")
        )


@pytest.mark.rule("PUR-01")
def test_campaign_uses_promotion_contact_not_verification_contact():
    user, _, data = resident(True)
    integrations.CALLS.clear()
    response = client.post(
        "/admin/sms-campaign",
        json={"message": "Accessory sale", "campaign_kind": "product"},
    )
    assert response.status_code == 200
    campaign_calls = integrations.calls()
    assert any(
        call["service"] == "sms" and call["phone"] == data["promo_phone"]
        for call in campaign_calls
    )
    for call in campaign_calls:
        flattened = integrations.flat(call)
        for value in (
            data["service_phone"],
            data["resident_name"],
            data["address"],
            data["footage_ref"],
        ):
            assert value not in flattened

    integrations.CALLS.clear()
    response = client.post(
        "/me/verify-footage",
        json={"footage_ref": data["footage_ref"]},
        headers=headers(user),
    )
    assert response.status_code == 200
    assert any(
        call["phone"] == data["service_phone"]
        for call in integrations.calls("sms")
    )
