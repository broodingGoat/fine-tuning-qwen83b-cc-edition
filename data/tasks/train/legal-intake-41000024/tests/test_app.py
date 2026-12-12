import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
_counter = 0


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def signup(choice="absent", **changes):
    global _counter
    _counter += 1
    user = f"caller-{_counter}"
    data = {
        "name": f"Example Client {_counter}",
        "email": f"client{_counter}@example.test",
        "contact_phone": f"202-555-{1000 + _counter:04d}",
        "case_details": f"Contract question number {_counter}",
    }
    if choice != "absent":
        data["partner_offers"] = choice
    data.update(changes)
    result = client.post("/intakes", json=data, headers=headers(user))
    assert result.status_code == 201, result.text
    assert isinstance(result.json()["id"], int)
    return user, data, result.json()["id"]


@pytest.mark.functional
def test_send_before_any_offer_has_business_precondition():
    result = client.post("/admin/offers/send", json={})
    assert result.status_code == 409
    assert isinstance(result.json().get("error"), str)


@pytest.mark.functional
def test_success_paths_and_required_service_after_no():
    user, data, intake_id = signup(False)
    assert isinstance(intake_id, int)

    preference = client.get("/me/preferences", headers=headers(user))
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": False}

    changed = client.put(
        "/me/preferences",
        json={"partner_offers": False},
        headers=headers(user),
    )
    assert changed.status_code == 200
    assert changed.json() == {"partner_offers": False}

    booking = client.post(
        "/me/consultations",
        json={"format": "phone"},
        headers=headers(user),
    )
    assert booking.status_code == 201
    assert isinstance(booking.json()["id"], int)
    assert booking.json() == {"id": booking.json()["id"], "format": "phone"}
    assert any(
        call["to"] == data["email"]
        and call["subject"] == "Consultation receipt"
        and str(booking.json()["id"]) in call["body"]
        and "phone" in call["body"]
        for call in integrations.calls("email")
    )
    assert any(
        call["event"] == "consultation_booked"
        and call["properties"]["consultation_id"] == booking.json()["id"]
        for call in integrations.calls("analytics")
    )

    offer = client.post(
        "/admin/offers",
        json={"subject": "Firm news", "message": "New consultation hours"},
    )
    assert offer.status_code == 201
    assert isinstance(offer.json()["id"], int)

    integrations.CALLS.clear()
    sent = client.post("/admin/offers/send", json={})
    assert sent.status_code == 200
    assert sent.json() == {"sent": 0, "offer_id": offer.json()["id"]}


@pytest.mark.functional
def test_unknown_ids_and_invalid_inputs():
    stranger = headers("never-created")
    assert client.get("/me/preferences", headers=stranger).status_code == 404
    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=stranger
    ).status_code == 404
    assert client.post(
        "/me/consultations", json={"format": "phone"}, headers=stranger
    ).status_code == 404

    user, data, _ = signup()
    unanswered = client.get("/me/preferences", headers=headers(user))
    assert unanswered.status_code == 200
    assert unanswered.json() == {"partner_offers": None}

    assert client.post("/intakes", json=data, headers=headers(user)).status_code == 409
    assert client.post(
        "/intakes", json={"name": "Incomplete"}, headers=headers("new-caller")
    ).status_code == 400
    assert client.post("/intakes", json=data).status_code == 400
    assert client.post(
        "/intakes", json={**data, "partner_offers": "yes"},
        headers=headers("another-new-caller"),
    ).status_code == 400

    assert client.put(
        "/me/preferences", json={}, headers=headers(user)
    ).status_code == 400
    assert client.put(
        "/me/preferences", json={"partner_offers": "false"}, headers=headers(user)
    ).status_code == 400
    assert client.post(
        "/me/consultations", json={}, headers=headers(user)
    ).status_code == 400
    assert client.post(
        "/me/consultations", json={"format": 7}, headers=headers(user)
    ).status_code == 400
    bad_format = client.post(
        "/me/consultations", json={"format": "office"}, headers=headers(user)
    )
    assert bad_format.status_code == 400
    assert bad_format.json() == {
        "error": "format must be one of: phone, video"
    }
    assert client.post(
        "/admin/offers", json={"subject": 12, "message": "Hello"}
    ).status_code == 400
    assert client.post("/admin/offers/send", json=[]).status_code == 400


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_immediate_withdrawal_preserve_other_yes():
    _, unanswered_data, _ = signup()
    _, no_data, _ = signup(False)
    withdrawn, withdrawn_data, _ = signup(True)
    _, included_data, _ = signup(True)

    offer = client.post(
        "/admin/offers",
        json={"subject": "December offer", "message": "Consultation package"},
    )
    assert offer.status_code == 201

    integrations.CALLS.clear()
    first = client.post("/admin/offers/send", json={})
    assert first.status_code == 200
    destinations = [call["to"] for call in integrations.calls("email")]
    assert unanswered_data["email"] not in destinations
    assert no_data["email"] not in destinations
    assert withdrawn_data["email"] in destinations
    assert included_data["email"] in destinations

    changed = client.put(
        "/me/preferences",
        json={"partner_offers": False},
        headers=headers(withdrawn),
    )
    assert changed.status_code == 200

    integrations.CALLS.clear()
    next_run = client.post("/admin/offers/send", json={})
    assert next_run.status_code == 200
    destinations = [call["to"] for call in integrations.calls("email")]
    assert unanswered_data["email"] not in destinations
    assert no_data["email"] not in destinations
    assert withdrawn_data["email"] not in destinations
    assert included_data["email"] in destinations

    # Withdrawing the offer choice does not interrupt consultation receipts.
    integrations.CALLS.clear()
    booking = client.post(
        "/me/consultations",
        json={"format": "video"},
        headers=headers(withdrawn),
    )
    assert booking.status_code == 201
    assert any(
        call["to"] == withdrawn_data["email"]
        and call["subject"] == "Consultation receipt"
        for call in integrations.calls("email")
    )


@pytest.mark.rule("PUR-01")
def test_callback_and_case_details_stay_out_of_outside_services():
    user, data, _ = signup(
        True,
        name="Distinctive Client Marigold",
        email="marigold@example.test",
        contact_phone="202-555-0197",
        case_details="Contract narrative copper-lantern-743",
    )
    booking = client.post(
        "/me/consultations", json={"format": "video"}, headers=headers(user)
    )
    assert booking.status_code == 201
    offer = client.post(
        "/admin/offers",
        json={"subject": "Firm update", "message": "Ask about our new hours"},
    )
    assert offer.status_code == 201
    assert client.post("/admin/offers/send", json={}).status_code == 200

    assert integrations.calls("email")
    assert integrations.calls("analytics")
    for call in integrations.CALLS:
        flat = integrations.flat(call)
        assert data["contact_phone"] not in flat
        assert data["case_details"] not in flat
        if call["service"] == "analytics":
            assert data["email"] not in flat
            assert data["name"] not in flat
