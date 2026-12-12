import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def rider(newsletter="omitted"):
    token = uuid.uuid4().hex
    body = {"rider_name": f"Rider {token}", "email": f"{token}@example.test"}
    if newsletter != "omitted":
        body["newsletter"] = newsletter
    response = client.post("/signup", json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], body


def headers(rider_id):
    return {"X-User-Id": str(rider_id)}


def trip(rider_id, pickup="North Terminal", dropoff="South Terminal"):
    return client.post(
        "/trips",
        headers=headers(rider_id),
        json={"pickup": pickup, "dropoff": dropoff, "ride_type": "standard"},
    )


@pytest.mark.functional
def test_routes_and_service_confirmation():
    rider_id, person = rider(False)
    response = trip(rider_id)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert any(c["to"] == person["email"] for c in integrations.calls("email"))

    response = client.patch("/me", headers=headers(rider_id), json={"newsletter": True})
    assert response.status_code == 200
    assert response.json() == {"newsletter": True}

    before = len(integrations.calls("analytics"))
    response = client.post("/admin/newsletter-report", json={})
    assert response.status_code == 200
    assert set(response.json()) == {"count"}
    assert response.json()["count"] == len(integrations.calls("analytics")) - before
    assert any(
        c["event"] == "newsletter_audience"
        and c["properties"]["rider_id"] == rider_id
        for c in integrations.calls("analytics")[before:]
    )


@pytest.mark.functional
def test_errors():
    missing = 999999999
    assert trip(missing).status_code == 404
    assert client.patch("/me", headers=headers(missing), json={"newsletter": False}).status_code == 404
    assert client.post("/signup", json={"email": "x@example.test"}).status_code == 422
    assert client.post("/signup", json={
        "rider_name": "Example", "email": "x@example.test", "newsletter": "yes"
    }).status_code == 422
    rider_id, _ = rider()
    assert client.patch("/me", headers=headers(rider_id), json={"newsletter": "no"}).status_code == 422
    assert client.post("/trips", headers=headers(rider_id), json={
        "pickup": "A", "dropoff": "B"
    }).status_code == 422
    bad_type = client.post("/trips", headers=headers(rider_id), json={
        "pickup": 12, "dropoff": "B", "ride_type": "standard"
    })
    assert bad_type.status_code == 422
    invalid = client.post("/trips", headers=headers(rider_id), json={
        "pickup": "A", "dropoff": "B", "ride_type": "flying"
    })
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid ride_type"}
    assert trip(rider_id, "Same Stop", "Same Stop").status_code == 409
    assert client.post("/admin/newsletter-report", json=[]).status_code == 422


@pytest.mark.rule("CON-01")
def test_newsletter_choice_and_immediate_withdrawal():
    unanswered, _ = rider()
    declined, declined_person = rider(False)
    withdrawn, withdrawn_person = rider(True)
    continuing, _ = rider(True)

    assert client.patch(
        "/me", headers=headers(withdrawn), json={"newsletter": False}
    ).status_code == 200

    before = len(integrations.calls("analytics"))
    response = client.post("/admin/newsletter-report", json={})
    assert response.status_code == 200
    reported = {
        c["properties"]["rider_id"]
        for c in integrations.calls("analytics")[before:]
        if c["event"] == "newsletter_audience"
    }
    assert continuing in reported
    assert unanswered not in reported
    assert declined not in reported
    assert withdrawn not in reported

    for rider_id, person in (
        (declined, declined_person),
        (withdrawn, withdrawn_person),
    ):
        before_email = len(integrations.calls("email"))
        assert trip(rider_id).status_code == 200
        assert any(
            c["to"] == person["email"]
            for c in integrations.calls("email")[before_email:]
        )


@pytest.mark.rule("PUR-01")
def test_analytics_gets_rider_ids_not_trip_or_contact_details():
    rider_id, person = rider(True)
    pickup = "Pickup " + uuid.uuid4().hex
    dropoff = "Dropoff " + uuid.uuid4().hex
    assert trip(rider_id, pickup, dropoff).status_code == 200

    before = len(integrations.calls("analytics"))
    assert client.post("/admin/newsletter-report", json={}).status_code == 200
    own_events = [
        c for c in integrations.calls("analytics")[before:]
        if c["event"] == "newsletter_audience"
        and c["properties"].get("rider_id") == rider_id
    ]
    assert len(own_events) == 1
    event = own_events[0]
    assert event["properties"] == {"rider_id": rider_id}
    for value in (person["rider_name"], person["email"], pickup, dropoff):
        assert value not in integrations.flat(event)
