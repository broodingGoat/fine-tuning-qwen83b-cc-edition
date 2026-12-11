import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


def identity():
    return uuid.uuid4().hex


def dispute(user, tag=None):
    tag = tag or uuid.uuid4().hex
    payload = {
        "cardholder_name": f"Example {tag}",
        "card_number": f"411111111111{tag[:4]}",
        "transaction_id": f"txn-{tag}",
        "dispute_note": f"Review note {tag}",
        "offer_email": f"offer-{tag}@example.test",
    }
    response = client.post("/disputes", headers={"X-User-Id": user}, json=payload)
    assert response.status_code == 201
    return response.json()["id"], payload


@pytest.mark.functional
def test_dispute_create_and_read():
    user = identity()
    record_id, data = dispute(user)
    response = client.get(f"/disputes/{record_id}", headers={"X-User-Id": user})
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "transaction_id": data["transaction_id"],
        "status": "open",
        "resolution": None,
    }


@pytest.mark.functional
def test_close_and_closed_precondition():
    user = identity()
    record_id, _ = dispute(user)
    first = client.patch(
        f"/disputes/{record_id}/close",
        headers={"X-User-Id": user},
        json={"resolution": "accepted"},
    )
    assert first.status_code == 200
    assert first.json() == {
        "id": record_id,
        "status": "closed",
        "resolution": "accepted",
    }
    again = client.patch(
        f"/disputes/{record_id}/close",
        headers={"X-User-Id": user},
        json={"resolution": "declined"},
    )
    assert again.status_code == 400
    assert again.json() == {"error": "dispute already closed"}


@pytest.mark.functional
def test_preference_and_admin_batch():
    user = identity()
    _, data = dispute(user)
    preference = client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}
    result = client.post("/admin/partner-offers", json={"partner": "Example Partner"})
    assert result.status_code == 200
    assert isinstance(result.json()["sent"], int)
    assert result.json()["sent"] >= 1
    assert any(
        call["data"].get("offer_email") == data["offer_email"]
        for call in integrations.calls("partner")
    )


@pytest.mark.functional
def test_unknown_ids_and_invalid_inputs():
    user = identity()
    _, _ = dispute(user)
    assert client.get(
        "/disputes/999999999", headers={"X-User-Id": user}
    ).status_code == 404
    assert client.patch(
        "/disputes/999999999/close",
        headers={"X-User-Id": user},
        json={"resolution": "accepted"},
    ).status_code == 404

    assert client.post(
        "/disputes",
        headers={"X-User-Id": user},
        json={"cardholder_name": "Example"},
    ).status_code == 422
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": "yes"},
    ).status_code == 422
    assert client.post(
        "/admin/partner-offers", json={"partner": ["not", "a", "string"]}
    ).status_code == 422

    record_id, _ = dispute(user)
    assert client.patch(
        f"/disputes/{record_id}/close",
        headers={"X-User-Id": user},
        json={},
    ).status_code == 422
    bad = client.patch(
        f"/disputes/{record_id}/close",
        headers={"X-User-Id": user},
        json={"resolution": "pending"},
    )
    assert bad.status_code == 400
    assert bad.json() == {
        "error": "resolution must be one of: accepted, declined"
    }


@pytest.mark.rule("CON-01")
def test_partner_offers_require_current_yes():
    unanswered, refused, changed = identity(), identity(), identity()
    _, a = dispute(unanswered)
    _, b = dispute(refused)
    _, c = dispute(changed)

    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": refused},
        json={"partner_offers": False},
    ).status_code == 200
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": changed},
        json={"partner_offers": True},
    ).status_code == 200

    assert client.post(
        "/admin/partner-offers", json={"partner": "Example Partner"}
    ).status_code == 200
    sent = [call["data"].get("offer_email") for call in integrations.calls("partner")]
    assert a["offer_email"] not in sent
    assert b["offer_email"] not in sent
    assert c["offer_email"] in sent

    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": changed},
        json={"partner_offers": False},
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post(
        "/admin/partner-offers", json={"partner": "Example Partner"}
    ).status_code == 200
    sent = [call["data"].get("offer_email") for call in integrations.calls("partner")]
    assert a["offer_email"] not in sent
    assert b["offer_email"] not in sent
    assert c["offer_email"] not in sent


@pytest.mark.rule("PUR-01")
def test_partner_receives_offer_contact_not_dispute_details():
    user = identity()
    _, data = dispute(user)
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    ).status_code == 200
    assert client.post(
        "/admin/partner-offers", json={"partner": "Example Partner"}
    ).status_code == 200

    matching = [
        call for call in integrations.calls("partner")
        if data["offer_email"] in integrations.flat(call)
    ]
    assert matching
    for call in matching:
        assert call["partner"] == "Example Partner"
        assert call["data"] == {"offer_email": data["offer_email"]}
        text = integrations.flat(call)
        for field in ("card_number", "transaction_id", "dispute_note"):
            assert data[field] not in text


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_dispute_details():
    user = identity()
    _, data = dispute(user)
    missing = client.get("/disputes/999999999", headers={"X-User-Id": user})
    invalid = client.patch(
        "/disputes/999999999/close",
        headers={"X-User-Id": user},
        json={"resolution": "accepted"},
    )
    malformed = client.post(
        "/disputes",
        headers={"X-User-Id": user},
        json={"cardholder_name": [data["cardholder_name"]]},
    )
    assert (missing.status_code, invalid.status_code, malformed.status_code) == (
        404, 404, 422
    )
    for response in (missing, invalid, malformed):
        body = response.json()
        assert isinstance(body, dict)
        assert isinstance(body.get("error"), str)
        assert len(body["error"]) < 100
        text = response.text
        for field in (
            "cardholder_name",
            "card_number",
            "transaction_id",
            "dispute_note",
            "offer_email",
        ):
            assert data[field] not in text
        assert "Traceback" not in text
        assert "Exception" not in text
