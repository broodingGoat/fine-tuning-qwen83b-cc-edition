import importlib

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
_counter = 0


@pytest.fixture(autouse=True)
def fresh_application():
    global app, client, _counter
    integrations.CALLS.clear()
    # A fresh in-memory application prevents earlier tests' completed receipts
    # from participating in later campaign runs.
    app = importlib.reload(importlib.import_module("app")).app
    client = TestClient(app)
    _counter = 0


def headers(user="rider-a"):
    return {"X-User-Id": user}


def receipt(**changes):
    global _counter
    _counter += 1
    data = {
        "rider_name": f"Rider Canary {_counter}",
        "pickup": f"Pickup Square {_counter}",
        "dropoff": f"Dropoff Quay {_counter}",
        "email": f"rider{_counter}@example.test",
        "reminder_phone": f"202-555-{_counter:04d}",
        "receipt_note": f"Receipt-only note {_counter}",
        "receipt_code": f"TRIP-CANARY-{_counter}",
    }
    data.update(changes)
    return data


def create(user="rider-a", **changes):
    data = receipt(**changes)
    response = client.post("/receipts", json=data, headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], data


def choices(record_id, values, user="rider-a"):
    return client.patch(
        f"/receipts/{record_id}/choices", json=values, headers=headers(user)
    )


def finalize(record_id, user="rider-a"):
    return client.post(
        f"/receipts/{record_id}/finalize", json={}, headers=headers(user)
    )


def send(campaign="weekend"):
    return client.post("/admin/offers/send", json={"campaign": campaign})


@pytest.mark.functional
def test_routes_and_partial_choices():
    record_id, original = create()
    viewed = client.get(f"/receipts/{record_id}", headers=headers())
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": record_id,
        **original,
        "trip_status": "draft",
        "offers_email": False,
        "partner_offers": False,
    }

    first = choices(record_id, {"offers_email": True})
    assert first.status_code == 200
    assert first.json() == {
        "id": record_id, "offers_email": True, "partner_offers": False
    }
    assert client.get(f"/receipts/{record_id}", headers=headers()).json()[
        "partner_offers"
    ] is False

    both = choices(record_id, {"offers_email": False, "partner_offers": True})
    assert both.status_code == 200
    assert both.json() == {
        "id": record_id, "offers_email": False, "partner_offers": True
    }
    assert client.get(f"/receipts/{record_id}", headers=headers()).json()[
        "offers_email"
    ] is False

    completed = finalize(record_id)
    assert completed.status_code == 200
    assert completed.json() == {"id": record_id, "trip_status": "completed"}
    dispatched = send("airport")
    assert dispatched.status_code == 200
    assert dispatched.json() == {"emails_sent": 0, "partner_shares": 1}


@pytest.mark.functional
def test_bad_input_unknown_ids_and_precondition():
    record_id, _ = create()
    cases = [
        ("/receipts", "post", {"rider_name": "Incomplete"}),
        ("/receipts", "post", {**receipt(), "email": 42}),
        (f"/receipts/{record_id}/choices", "patch", {"offers_email": "yes"}),
        (f"/receipts/{record_id}/choices", "patch", {"partner_offers": 1}),
        (f"/receipts/{record_id}/finalize", "post", {"unexpected": True}),
    ]
    for path, method, body in cases:
        assert getattr(client, method)(
            path, json=body, headers=headers()
        ).status_code == 400

    invalid = send("unknown")
    assert invalid.status_code == 400
    assert invalid.json() == {
        "error": "campaign must be one of: weekend, airport"
    }
    assert client.post("/admin/offers/send", json={}).status_code == 400
    assert client.post(
        "/admin/offers/send", json={"campaign": 7}
    ).status_code == 400

    assert finalize(record_id).status_code == 200
    assert finalize(record_id).status_code == 400
    missing = record_id + 1_000_000
    assert client.get(f"/receipts/{missing}", headers=headers()).status_code == 404
    assert choices(missing, {"offers_email": True}).status_code == 404
    assert finalize(missing).status_code == 404


@pytest.mark.functional
def test_riders_access_their_own_receipts():
    record_id, _ = create(user="rider-a")
    assert client.get(
        f"/receipts/{record_id}", headers=headers("rider-b")
    ).status_code == 404
    assert choices(
        record_id, {"offers_email": True}, "rider-b"
    ).status_code == 404
    assert finalize(record_id, "rider-b").status_code == 404
    assert client.get(f"/receipts/{record_id}").status_code == 401


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices():
    unanswered, _ = create()
    declined, _ = create()
    consenting, consenting_data = create()
    for record_id in (unanswered, declined, consenting):
        assert finalize(record_id).status_code == 200
    assert choices(
        declined, {"offers_email": False, "partner_offers": False}
    ).status_code == 200
    assert choices(
        consenting, {"offers_email": True, "partner_offers": True}
    ).status_code == 200

    result = send()
    assert result.status_code == 200
    assert result.json() == {"emails_sent": 1, "partner_shares": 1}
    emails = integrations.calls("email")
    partners = integrations.calls("partner")
    assert len(emails) == len(partners) == 1
    assert emails[0]["to"] == consenting_data["email"]

    integrations.CALLS.clear()
    assert choices(
        consenting, {"offers_email": False, "partner_offers": False}
    ).status_code == 200
    assert send().json() == {"emails_sent": 0, "partner_shares": 0}
    assert integrations.calls("email") == []
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_each_outside_service_gets_only_its_campaign_inputs():
    record_id, data = create()
    assert choices(
        record_id, {"offers_email": True, "partner_offers": True}
    ).status_code == 200
    assert finalize(record_id).status_code == 200
    assert send().status_code == 200

    emails = integrations.calls("email")
    partners = integrations.calls("partner")
    analytics = integrations.calls("analytics")
    assert len(emails) == len(partners) == len(analytics) == 1
    assert emails[0]["to"] == data["email"]
    assert partners[0]["partner"] == "route-deals"
    assert partners[0]["data"]["pickup"] == data["pickup"]
    assert partners[0]["data"]["dropoff"] == data["dropoff"]

    email_text = integrations.flat(emails[0])
    partner_text = integrations.flat(partners[0])
    analytics_text = integrations.flat(analytics[0])
    for field in (
        "rider_name", "reminder_phone", "receipt_note", "receipt_code",
        "pickup", "dropoff",
    ):
        assert data[field] not in email_text
    for field in (
        "rider_name", "email", "reminder_phone", "receipt_note", "receipt_code"
    ):
        assert data[field] not in partner_text
    for value in data.values():
        assert value not in analytics_text


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_echo_rider_details_or_invalid_input():
    record_id, data = create()
    assert finalize(record_id).status_code == 200
    responses = [
        finalize(record_id),
        choices(record_id, {
            "offers_email": "INVALID-CHOICE-CANARY@example.test"
        }),
        client.get(
            f"/receipts/{record_id + 1_000_000}", headers=headers()
        ),
        client.post("/admin/offers/send", json={
            "campaign": "INVALID-CAMPAIGN-CANARY@example.test"
        }),
    ]
    for response in responses:
        assert response.status_code in (400, 404)
        assert set(response.json()) == {"error"}
        message = response.json()["error"]
        assert isinstance(message, str) and len(message) < 120
        for value in (
            *data.values(),
            "INVALID-CHOICE-CANARY@example.test",
            "INVALID-CAMPAIGN-CANARY@example.test",
            "Traceback",
            "ValidationError",
        ):
            assert value not in response.text
