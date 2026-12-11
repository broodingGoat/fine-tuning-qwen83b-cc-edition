import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": "visitor-" + uuid.uuid4().hex}


def visit(headers, **changes):
    payload = {
        "name": "Casey Example",
        "company": "Example Works",
        "photo_id_number": "FAKE-ID-555-1042",
        "offer_email": "casey@example.test",
        "entry_type": "guest",
    }
    payload.update(changes)
    response = client.post("/visits", json=payload, headers=headers)
    assert response.status_code == 200
    return response.json()["visit_id"]


def dispatch(visit_id):
    return client.post("/admin/offers/send", json={"visit_id": visit_id})


def optional_calls():
    return [c for c in integrations.CALLS if c["service"] in ("email", "partner")]


@pytest.mark.functional
def test_route_success_and_checkout_precondition():
    headers = user()
    visit_id = visit(headers)

    response = client.get(f"/visits/{visit_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "visit_id": visit_id,
        "name": "Casey Example",
        "company": "Example Works",
        "entry_type": "guest",
        "status": "checked_in",
    }

    response = client.put("/me/offers", json={"partner_offers": True}, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = dispatch(visit_id)
    assert response.status_code == 200
    assert response.json() == {"sent": True}

    response = client.get("/me/data", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"partner_offers", "visits", "destinations"}
    assert data["partner_offers"] is True
    assert data["visits"] == [{
        "visit_id": visit_id,
        "name": "Casey Example",
        "company": "Example Works",
        "photo_id_number": "FAKE-ID-555-1042",
        "offer_email": "casey@example.test",
        "entry_type": "guest",
        "status": "checked_in",
    }]
    assert isinstance(data["destinations"], list)

    response = client.post(f"/visits/{visit_id}/checkout", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"visit_id": visit_id, "status": "checked_out"}
    assert client.post(f"/visits/{visit_id}/checkout", headers=headers).status_code == 409
    assert dispatch(visit_id).status_code == 409


@pytest.mark.functional
def test_unknown_ids_and_bad_json():
    headers = user()
    assert client.get("/visits/999999999", headers=headers).status_code == 404
    assert client.post("/visits/999999999/checkout", headers=headers).status_code == 404
    assert dispatch(999999999).status_code == 404

    assert client.post("/visits", json={"name": "Nobody"}, headers=headers).status_code == 400
    assert client.put(
        "/me/offers", json={"partner_offers": "yes"}, headers=headers
    ).status_code == 400
    assert client.post(
        "/admin/offers/send", json={"visit_id": "1"}
    ).status_code == 400

    bad = {
        "name": "Casey Example",
        "company": "Example Works",
        "photo_id_number": "FAKE-ID-555-1042",
        "offer_email": "casey@example.test",
        "entry_type": "vendor",
    }
    response = client.post("/visits", json=bad, headers=headers)
    assert response.status_code == 400
    assert response.json() == {"error": "entry_type must be one of: guest, contractor"}


@pytest.mark.rule("CON-01")
def test_no_answer_no_and_immediate_withdrawal():
    unanswered = user()
    unanswered_id = visit(unanswered)
    integrations.CALLS.clear()
    assert dispatch(unanswered_id).json() == {"sent": False}
    assert optional_calls() == []

    declined = user()
    declined_id = visit(declined)
    assert client.put(
        "/me/offers", json={"partner_offers": False}, headers=declined
    ).status_code == 200
    integrations.CALLS.clear()
    assert dispatch(declined_id).json() == {"sent": False}
    assert optional_calls() == []

    changed = user()
    changed_id = visit(changed)
    assert client.put(
        "/me/offers", json={"partner_offers": True}, headers=changed
    ).status_code == 200
    assert dispatch(changed_id).json() == {"sent": True}
    assert {c["service"] for c in optional_calls()} == {"email", "partner"}

    assert client.put(
        "/me/offers", json={"partner_offers": False}, headers=changed
    ).status_code == 200
    integrations.CALLS.clear()
    assert dispatch(changed_id).json() == {"sent": False}
    assert optional_calls() == []


@pytest.mark.rule("PUR-01")
def test_checkin_details_stay_out_of_offer_and_analytics_calls():
    headers = user()
    visit_id = visit(
        headers,
        name="Canary Name 555",
        photo_id_number="FAKE-PHOTO-ID-555-90876",
        offer_email="canary@example.test",
    )
    assert client.put(
        "/me/offers", json={"partner_offers": True}, headers=headers
    ).status_code == 200
    assert dispatch(visit_id).json() == {"sent": True}

    assert {c["service"] for c in integrations.CALLS} == {
        "analytics", "email", "partner"
    }
    for call in integrations.CALLS:
        text = integrations.flat(call)
        assert "Canary Name 555" not in text
        assert "FAKE-PHOTO-ID-555-90876" not in text
        if call["service"] == "analytics":
            assert "canary@example.test" not in text
            assert "Example Works" not in text


@pytest.mark.rule("TRN-01")
def test_data_page_includes_stored_details_and_actual_destinations():
    headers = user()
    visit_id = visit(
        headers,
        name="Morgan Visitor",
        company="Demo Studio",
        photo_id_number="FAKE-ID-555-7771",
        offer_email="morgan@example.test",
    )
    assert client.put(
        "/me/offers", json={"partner_offers": True}, headers=headers
    ).status_code == 200
    assert dispatch(visit_id).json() == {"sent": True}
    assert client.put(
        "/me/offers", json={"partner_offers": False}, headers=headers
    ).status_code == 200

    response = client.get("/me/data", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["partner_offers"] is False
    assert data["visits"] == [{
        "visit_id": visit_id,
        "name": "Morgan Visitor",
        "company": "Demo Studio",
        "photo_id_number": "FAKE-ID-555-7771",
        "offer_email": "morgan@example.test",
        "entry_type": "guest",
        "status": "checked_in",
    }]
    assert set(data["destinations"]) == {
        c["service"] for c in integrations.CALLS
    }
