import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def identity():
    return {"X-User-Id": f"rider-{uuid.uuid4().hex}"}


def trip_data(**changes):
    data = {
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "Harbor Hotel",
        "email": "rider@example.test",
        "trip_update_phone": "202-555-0147",
    }
    data.update(changes)
    return data


def make_trip(identity, **changes):
    response = client.post("/trips", headers=identity, json=trip_data(**changes))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_all_routes_and_delivery(identity):
    data = trip_data()
    trip_id = make_trip(identity)
    receipt = client.get(f"/trips/{trip_id}", headers=identity)
    assert receipt.status_code == 200
    assert receipt.json() == {"id": trip_id, **data}

    assert client.get("/me/preferences", headers=identity).status_code == 200
    preference = client.put(
        "/me/preferences", headers=identity, json={"partner_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}
    current = client.get("/me/preferences", headers=identity)
    assert current.status_code == 200
    assert current.json() == {"partner_offers": True}

    delivery = client.post(
        "/admin/partner-offers", json={"trip_id": trip_id, "partner": "hotel"}
    )
    assert delivery.status_code == 200
    assert delivery.json() == {"sent": True}
    assert any(c["to"] == data["email"] for c in integrations.calls("email"))
    assert any(
        c["phone"] == data["trip_update_phone"] for c in integrations.calls("sms")
    )


@pytest.mark.functional
def test_errors(identity):
    assert client.get("/trips/99999999", headers=identity).status_code == 404
    assert client.post(
        "/admin/partner-offers", json={"trip_id": 99999999, "partner": "hotel"}
    ).status_code == 404

    assert client.post(
        "/trips", headers=identity, json={"rider_name": "Example Rider"}
    ).status_code == 422
    assert client.post(
        "/trips", headers=identity, json=trip_data(trip_update_phone=123)
    ).status_code == 422
    assert client.put(
        "/me/preferences", headers=identity, json={"partner_offers": "yes"}
    ).status_code == 422

    trip_id = make_trip(identity)
    assert client.post(
        "/admin/partner-offers", json={"trip_id": trip_id}
    ).status_code == 422
    invalid = client.post(
        "/admin/partner-offers", json={"trip_id": trip_id, "partner": "airline"}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid partner"}

    same_place = client.post(
        "/trips", headers=identity,
        json=trip_data(pickup="Same Stop", dropoff="Same Stop"),
    )
    assert same_place.status_code == 400
    assert isinstance(same_place.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_partner_delivery_needs_a_current_yes(identity):
    trip_id = make_trip(identity)
    request = {"trip_id": trip_id, "partner": "dining"}

    never_answered = client.post("/admin/partner-offers", json=request)
    assert never_answered.status_code == 200
    assert never_answered.json() == {"sent": False}
    assert integrations.calls("partner") == []

    assert client.put(
        "/me/preferences", headers=identity, json={"partner_offers": True}
    ).status_code == 200
    approved = client.post("/admin/partner-offers", json=request)
    assert approved.status_code == 200
    assert approved.json() == {"sent": True}
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/me/preferences", headers=identity, json={"partner_offers": False}
    ).status_code == 200
    withdrawn = client.post("/admin/partner-offers", json=request)
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"sent": False}
    assert len(integrations.calls("partner")) == 1

    other = {
        "X-User-Id": f"rider-{uuid.uuid4().hex}"
    }
    other_trip = make_trip(other)
    assert client.put(
        "/me/preferences", headers=other, json={"partner_offers": False}
    ).status_code == 200
    declined = client.post(
        "/admin/partner-offers",
        json={"trip_id": other_trip, "partner": "hotel"},
    )
    assert declined.status_code == 200
    assert declined.json() == {"sent": False}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs(identity):
    data = trip_data(
        rider_name="Mira Purpose Example",
        pickup="Purpose Pickup 731",
        dropoff="Purpose Dropoff 842",
        email="mira-purpose@example.test",
        trip_update_phone="202-555-0186",
    )
    trip_id = make_trip(identity, **data)

    emails = integrations.calls("email")
    texts = integrations.calls("sms")
    assert emails and texts
    assert all(c["to"] == data["email"] for c in emails)
    assert all(data["trip_update_phone"] not in integrations.flat(c) for c in emails)
    assert all(c["phone"] == data["trip_update_phone"] for c in texts)
    assert all(c["text"] == "Trip receipt ready" for c in texts)

    client.put("/me/preferences", headers=identity, json={"partner_offers": True})
    response = client.post(
        "/admin/partner-offers",
        json={"trip_id": trip_id, "partner": "hotel"},
    )
    assert response.status_code == 200
    offers = integrations.calls("partner")
    assert len(offers) == 1
    assert offers[0]["partner"] == "hotel"
    assert data["dropoff"] in integrations.flat(offers[0])
    for unrelated in (
        data["rider_name"],
        data["pickup"],
        data["email"],
        data["trip_update_phone"],
    ):
        assert unrelated not in integrations.flat(offers[0])


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_trip_details(identity, caplog, capsys):
    values = {
        "rider_name": "Canary Rider QZV",
        "pickup": "Canary Pickup QZV",
        "dropoff": "Canary Dropoff QZV",
        "email": "canary-qzv@example.test",
        "trip_update_phone": "202-555-0198",
    }
    caplog.set_level(logging.DEBUG)
    trip_id = make_trip(identity, **values)
    client.get(f"/trips/{trip_id}", headers=identity)
    client.put("/me/preferences", headers=identity, json={"partner_offers": True})
    client.post(
        "/admin/partner-offers",
        json={"trip_id": trip_id, "partner": "hotel"},
    )
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in values.values():
        assert value not in output
