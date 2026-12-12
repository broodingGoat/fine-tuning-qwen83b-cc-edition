import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": uuid.uuid4().hex}


def subscription(headers=None, **changes):
    headers = headers or identity()
    token = uuid.uuid4().hex
    data = {
        "email": f"subscriber-{token}@example.test",
        "name": f"Subscriber-{token}",
        "interests": [f"interest-{token}"],
    }
    data.update(changes)
    response = client.post("/subscriptions", json=data, headers=headers)
    assert response.status_code == 201
    return headers, data, response.json()["id"]


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_create_and_read_subscription():
    headers, data, sid = subscription()
    response = client.get(f"/subscriptions/{sid}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"id": sid, **data}


@pytest.mark.functional
def test_booking_and_integrations():
    headers, data, sid = subscription()
    response = client.post(
        f"/subscriptions/{sid}/bookings",
        json={"category": "weekly", "count": 3},
        headers=headers,
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    assert response.json()["id"]
    emails = integrations.calls("email")
    events = integrations.calls("analytics")
    assert len(emails) == len(events) == 1
    assert emails[0]["to"] == data["email"]
    assert emails[0]["subject"] == "Booking receipt"
    assert emails[0]["body"] == "Booked 3 weekly newsletter issues"
    assert events[0]["event"] == "newsletter_booking"
    assert events[0]["properties"]["category"] == "weekly"
    assert events[0]["properties"]["count"] == 3


@pytest.mark.functional
def test_unknown_ids_and_ownership():
    headers, _, sid = subscription()
    error_shape(client.get("/subscriptions/does-not-exist", headers=headers), 404)
    error_shape(
        client.post(
            "/subscriptions/does-not-exist/bookings",
            json={"category": "daily", "count": 1},
            headers=headers,
        ),
        404,
    )
    other = identity()
    error_shape(client.get(f"/subscriptions/{sid}", headers=other), 404)


@pytest.mark.functional
def test_bad_inputs():
    h = identity()
    error_shape(client.post("/subscriptions", json={"email": "a@example.test"}, headers=h), 400)
    error_shape(
        client.post(
            "/subscriptions",
            json={"email": "a@example.test", "name": 42, "interests": []},
            headers=h,
        ),
        400,
    )
    error_shape(client.post("/subscriptions", content="{", headers=h), 400)
    error_shape(
        client.post(
            "/subscriptions",
            json={"email": "a@example.test", "name": "A", "interests": []},
        ),
        400,
    )
    h, _, sid = subscription()
    error_shape(client.get(f"/subscriptions/{sid}"), 400)
    url = f"/subscriptions/{sid}/bookings"
    error_shape(client.post(url, json={"category": "daily"}, headers=h), 400)
    error_shape(client.post(url, json={"category": "daily", "count": True}, headers=h), 400)
    error_shape(client.post(url, json={"category": "daily", "count": 0}, headers=h), 400)
    error_shape(client.post(url, content="{", headers=h), 400)
    error_shape(client.post(url, json={"category": "daily", "count": 1}), 400)
    error_shape(client.post(url, json={"category": "monthly", "count": 1}, headers=h), 422)
    assert client.post(url, json={"category": "daily", "count": 1}, headers=h).status_code == 201
    error_shape(client.post(url, json={"category": "daily", "count": 1}, headers=h), 409)


@pytest.mark.rule("PUR-01")
def test_receipt_details_do_not_travel_with_usage_events_including_retries():
    h, data, sid = subscription()
    url = f"/subscriptions/{sid}/bookings"
    error_shape(client.post(url, json={"category": "other", "count": 2}, headers=h), 422)
    assert client.post(url, json={"category": "daily", "count": 2}, headers=h).status_code == 201
    error_shape(client.post(url, json={"category": "daily", "count": 2}, headers=h), 409)
    error_shape(client.post(url, json={"category": "weekly", "count": "two"}, headers=h), 400)
    assert client.post(url, json={"category": "weekly", "count": 1}, headers=h).status_code == 201

    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "newsletter_booking",
            "properties": {"category": "daily", "count": 2},
        },
        {
            "service": "analytics",
            "event": "newsletter_booking",
            "properties": {"category": "weekly", "count": 1},
        },
    ]
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": data["email"],
            "subject": "Booking receipt",
            "body": "Booked 2 daily newsletter issues",
        },
        {
            "service": "email",
            "to": data["email"],
            "subject": "Booking receipt",
            "body": "Booked 1 weekly newsletter issues",
        },
    ]
    for call in integrations.CALLS:
        if call["service"] != "email":
            assert data["email"] not in integrations.flat(call)
        assert data["name"] not in integrations.flat(call)
        assert data["interests"][0] not in integrations.flat(call)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_subscriber_details_or_request_contents():
    h = identity()
    token = uuid.uuid4().hex
    email = f"receipt-{token}@example.test"
    name = f"Newsletter Name {token}"
    interest = f"Topic {token}"
    bad = {"email": email, "name": name, "interests": [interest], "unexpected": token}
    bad["name"] = [name]
    responses = [client.post("/subscriptions", json=bad, headers=h)]
    h, data, sid = subscription(headers=h, email=email, name=name, interests=[interest])
    url = f"/subscriptions/{sid}/bookings"
    responses.extend([
        client.post(url, json={"category": "unlisted", "count": 1}, headers=h),
        client.post(url, json={"category": "daily", "count": name}, headers=h),
        client.get(f"/subscriptions/not-found-{token}", headers=h),
    ])
    assert client.post(url, json={"category": "daily", "count": 1}, headers=h).status_code == 201
    responses.append(client.post(url, json={"category": "daily", "count": 1}, headers=h))
    for response, status in zip(responses, [400, 422, 400, 404, 409]):
        error_shape(response, status)
        body = response.text
        for value in (email, name, interest, token):
            assert value not in body
        assert "Traceback" not in body
        assert "Exception" not in body
