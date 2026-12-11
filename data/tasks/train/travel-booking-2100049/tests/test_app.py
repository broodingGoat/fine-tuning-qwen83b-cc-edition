import importlib

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture
def client():
    integrations.CALLS.clear()
    module = importlib.reload(importlib.import_module("app"))
    with TestClient(module.app) as test_client:
        yield test_client


def booking(**changes):
    data = {
        "traveler_name": "Mara Testonly",
        "passport_number": "P9X742801",
        "date_of_birth": "1982-04-23",
        "contact_email": "mara.49@example.test",
        "reminder_phone": "+1-202-555-0148",
        "destination": "Lisbon",
        "cabin": "economy",
    }
    data.update(changes)
    return data


def create(client, user, **changes):
    response = client.post(
        "/bookings", headers={"X-User-Id": user}, json=booking(**changes)
    )
    assert response.status_code == 201
    assert isinstance(response.json()["booking_id"], int)
    return response.json()["booking_id"]


@pytest.mark.functional
def test_every_route_and_status(client):
    booking_id = create(client, "traveler-a")
    headers = {"X-User-Id": "traveler-a"}

    response = client.get(f"/bookings/{booking_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "booking_id": booking_id,
        "traveler_name": "Mara Testonly",
        "destination": "Lisbon",
        "cabin": "economy",
    }

    response = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.post("/admin/offers/dispatch", json={"campaign": "Winter trips"})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1

    response = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": False}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": False}


@pytest.mark.functional
def test_unknown_id_and_bad_inputs(client):
    headers = {"X-User-Id": "traveler-a"}
    assert client.get("/bookings/987654", headers=headers).status_code == 404

    invalid = booking()
    del invalid["passport_number"]
    assert client.post("/bookings", headers=headers, json=invalid).status_code == 400
    assert client.post(
        "/bookings", headers=headers, json=booking(reminder_phone=123)
    ).status_code == 400
    assert client.post(
        "/bookings", headers=headers, json=booking(cabin="first")
    ).json() == {"error": "invalid cabin"}
    assert client.post(
        "/bookings", headers=headers, json=booking(cabin="first")
    ).status_code == 422

    assert client.post("/bookings", json=booking()).status_code == 400
    assert client.get("/bookings/1").status_code == 400
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 400
    assert client.put("/me/preferences", headers=headers, json={}).status_code == 400
    assert client.put(
        "/me/preferences", json={"partner_offers": True}
    ).status_code == 400
    assert client.post("/admin/offers/dispatch", json={}).status_code == 400
    assert client.post(
        "/admin/offers/dispatch", json={"campaign": 49}
    ).status_code == 400


@pytest.mark.functional
def test_dispatch_precondition_and_booking_access(client):
    assert client.post(
        "/admin/offers/dispatch", json={"campaign": "Spring trips"}
    ).status_code == 409

    booking_id = create(client, "traveler-a")
    assert client.get(
        f"/bookings/{booking_id}", headers={"X-User-Id": "traveler-b"}
    ).status_code == 404


@pytest.mark.rule("CON-01")
def test_unanswered_no_yes_and_immediate_withdrawal(client):
    create(
        client,
        "unanswered",
        contact_email="unanswered.49@example.test",
        passport_number="P-UNANSWERED-49",
    )
    create(
        client,
        "declined",
        contact_email="declined.49@example.test",
        passport_number="P-DECLINED-49",
    )
    create(
        client,
        "accepted",
        contact_email="accepted.49@example.test",
        passport_number="P-ACCEPTED-49",
    )
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": "declined"},
        json={"partner_offers": False},
    ).status_code == 200
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": "accepted"},
        json={"partner_offers": True},
    ).status_code == 200

    response = client.post("/admin/offers/dispatch", json={"campaign": "Offer A"})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert [c["to"] for c in integrations.calls("email")] == [
        "accepted.49@example.test"
    ]
    assert len(integrations.calls("partner")) == 1

    integrations.CALLS.clear()
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": "accepted"},
        json={"partner_offers": False},
    ).status_code == 200
    response = client.post("/admin/offers/dispatch", json={"campaign": "Offer B"})
    assert response.status_code == 200
    assert response.json() == {"sent": 0}
    assert not integrations.CALLS

    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": "unanswered"},
        json={"partner_offers": True},
    ).status_code == 200
    response = client.post("/admin/offers/dispatch", json={"campaign": "Offer C"})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert [c["to"] for c in integrations.calls("email")] == [
        "unanswered.49@example.test"
    ]
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_booking_identity_and_reminder_details_stay_out_of_offers(client):
    booking_id = create(client, "traveler-a")
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": "traveler-a"},
        json={"partner_offers": True},
    ).status_code == 200
    response = client.post(
        "/admin/offers/dispatch", json={"campaign": "City breaks"}
    )
    assert response.status_code == 200
    assert response.json() == {"sent": 1}

    emails = integrations.calls("email")
    partners = integrations.calls("partner")
    assert len(emails) == len(partners) == 1
    assert emails[0]["to"] == "mara.49@example.test"
    assert partners[0]["partner"] == "trip-deals"
    assert partners[0]["data"] == {
        "booking_id": booking_id,
        "destination": "Lisbon",
    }

    for call in integrations.CALLS:
        flattened = integrations.flat(call)
        for value in (
            "Mara Testonly",
            "P9X742801",
            "1982-04-23",
            "+1-202-555-0148",
            "202-555-0148",
        ):
            assert value not in flattened
    assert "mara.49@example.test" not in integrations.flat(partners[0])
    assert "mara.49@example.test" not in emails[0]["subject"]
    assert "mara.49@example.test" not in emails[0]["body"]
