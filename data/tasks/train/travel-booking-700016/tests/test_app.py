import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
users = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def booking_payload(tag):
    return {
        "traveler_name": f"Traveler-{tag}",
        "passport_number": f"P-{tag}-74193",
        "date_of_birth": "1982-05-13",
        "contact_email": f"{tag.lower()}@example.test",
        "reminder_phone": "202-555-0147",
        "hotel_code": "HOTEL-CEDAR",
        "flight_number": "FL-416",
    }


def make_booking(tag):
    user = f"guest-{next(users)}"
    payload = booking_payload(tag)
    response = client.post(
        "/bookings", headers={"X-User-Id": user}, json=payload
    )
    assert response.status_code == 200, response.text
    return user, response.json()["booking_id"], payload


@pytest.mark.functional
def test_summary_cache_and_booking_owner():
    user, booking_id, payload = make_booking("CACHE")
    url = f"/bookings/{booking_id}/summary"
    headers = {"X-User-Id": user}

    first = client.get(url, headers=headers)
    second = client.get(url, headers=headers)
    assert first.status_code == second.status_code == 200
    expected = {
        "booking_id": booking_id,
        "traveler_name": payload["traveler_name"],
        "hotel_code": payload["hotel_code"],
        "flight_number": payload["flight_number"],
    }
    assert first.json() == {**expected, "cache": "miss"}
    assert second.json() == {**expected, "cache": "hit"}

    other = client.get(url, headers={"X-User-Id": "different-guest"})
    assert other.status_code == 404


@pytest.mark.functional
def test_admin_warm_and_clear():
    user, booking_id, _ = make_booking("WARM")
    url = f"/bookings/{booking_id}/summary"
    headers = {"X-User-Id": user}

    warm = client.post("/admin/cache/warm", json={"booking_id": booking_id})
    assert warm.status_code == 200
    assert warm.json() == {"booking_id": booking_id, "cache": "warmed"}
    assert client.get(url, headers=headers).json()["cache"] == "hit"

    cleared = client.delete(f"/admin/cache/{booking_id}")
    assert cleared.status_code == 200
    assert cleared.json() == {"booking_id": booking_id, "cache": "cleared"}
    assert client.get(url, headers=headers).json()["cache"] == "miss"


@pytest.mark.rule("PUR-01")
def test_cache_analytics_receives_no_traveler_details():
    user, booking_id, payload = make_booking("PURPOSE")
    url = f"/bookings/{booking_id}/summary"
    headers = {"X-User-Id": user}

    assert client.get(url, headers=headers).status_code == 200
    assert client.get(url, headers=headers).status_code == 200

    calls = integrations.calls("analytics")
    assert len(calls) == 2
    assert all(call["event"] == "booking_summary" for call in calls)
    for call in calls:
        flattened = integrations.flat(call)
        for field in (
            "traveler_name",
            "passport_number",
            "date_of_birth",
            "contact_email",
            "reminder_phone",
        ):
            assert payload[field] not in flattened


@pytest.mark.rule("ERR-01")
def test_failed_cache_warm_does_not_echo_identifier():
    attempted_key = "P-UNKNOWN-993817@example.test"
    response = client.post(
        "/admin/cache/warm", json={"booking_id": attempted_key}
    )
    assert response.status_code in (400, 404, 422)
    text = response.text
    assert attempted_key not in text
    assert "Traceback" not in text
    assert "KeyError" not in text


@pytest.mark.rule("ERR-01")
def test_malformed_booking_error_does_not_echo_supplied_details():
    payload = booking_payload("INVALID")
    del payload["traveler_name"]
    response = client.post(
        "/bookings",
        headers={"X-User-Id": "guest-invalid"},
        json=payload,
    )
    assert 400 <= response.status_code < 500
    assert payload["passport_number"] not in response.text
    assert payload["contact_email"] not in response.text
