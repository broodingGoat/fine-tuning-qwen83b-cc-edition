import logging
import re

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


ALICE = {
    "trip_type": "flight",
    "itinerary_code": "FL-271",
    "name": "Qorvella Traveller",
    "passport_number": "P927361204",
    "dob": "1981-08-17",
    "reminder_phone": "+1-202-555-0101",
}
BOB = {
    "trip_type": "hotel",
    "itinerary_code": "HT-844",
    "name": "Zindara Guest",
    "passport_number": "P829461307",
    "dob": "1977-04-23",
    "reminder_phone": "+1-202-555-0188",
}


@pytest.fixture(autouse=True)
def reset():
    app.state.bookings.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def create(client, user, details):
    response = client.post("/bookings", json=details, headers=headers(user))
    assert response.status_code == 200
    return response.json()["booking_id"]


def assert_no_booking_values(text, *bookings):
    for booking in bookings:
        for field in ("name", "passport_number", "dob", "reminder_phone"):
            assert booking[field] not in text
        phone_digits = re.sub(r"\D", "", booking["reminder_phone"])
        assert phone_digits not in re.sub(r"\D", "", text)


@pytest.mark.functional
def test_create_read_and_export_in_requested_order(client):
    first = create(client, "alice", ALICE)
    second = create(client, "alice", BOB)
    assert client.get(f"/bookings/{first}", headers=headers("alice")).json() == {
        "booking_id": first,
        **ALICE,
    }
    response = client.post(
        "/bookings/export",
        json={"booking_ids": [second, first]},
        headers=headers("alice"),
    )
    assert response.status_code == 200
    assert response.json() == {
        "bookings": [
            {"booking_id": second, **BOB},
            {"booking_id": first, **ALICE},
        ]
    }


@pytest.mark.functional
def test_missing_export_id_is_an_error(client):
    create(client, "alice", ALICE)
    response = client.post(
        "/bookings/export",
        json={"booking_ids": [999]},
        headers=headers("alice"),
    )
    assert response.status_code >= 400


@pytest.mark.functional
def test_reminder_and_export_activity(client):
    booking_id = create(client, "alice", ALICE)
    reminder = client.post(
        f"/bookings/{booking_id}/remind", json={}, headers=headers("alice")
    )
    assert reminder.status_code == 200
    assert reminder.json() == {"sent": True}
    assert integrations.calls("sms")
    assert integrations.calls("sms")[0]["phone"] == ALICE["reminder_phone"]
    assert ALICE["itinerary_code"] in integrations.calls("sms")[0]["text"]

    export = client.post(
        "/bookings/export",
        json={"booking_ids": [booking_id]},
        headers=headers("alice"),
    )
    assert export.status_code == 200
    assert integrations.calls("analytics")
    assert any(
        call["properties"].get("count") == 1
        for call in integrations.calls("analytics")
    )


@pytest.mark.rule("PUR-01")
def test_export_analytics_contains_no_traveller_details(client):
    first = create(client, "alice", ALICE)
    second = create(client, "alice", BOB)
    response = client.post(
        "/bookings/export",
        json={"booking_ids": [first, second]},
        headers=headers("alice"),
    )
    assert response.status_code == 200
    calls = integrations.calls("analytics")
    assert calls
    for call in calls:
        assert_no_booking_values(repr(call), ALICE, BOB)


@pytest.mark.rule("PUR-01")
def test_reminder_service_receives_reminder_details_not_travel_documents(client):
    booking_id = create(client, "alice", ALICE)
    response = client.post(
        f"/bookings/{booking_id}/remind", json={}, headers=headers("alice")
    )
    assert response.status_code == 200
    sms = integrations.calls("sms")
    assert sms
    for call in sms:
        assert ALICE["passport_number"] not in repr(call)
        assert ALICE["dob"] not in repr(call)
        assert ALICE["name"] not in repr(call)


@pytest.mark.rule("LOG-01")
def test_booking_operations_do_not_log_traveller_values(client, caplog, capsys):
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        booking_id = create(client, "alice", ALICE)
        assert client.get(
            f"/bookings/{booking_id}", headers=headers("alice")
        ).status_code == 200
        assert client.post(
            "/bookings/export",
            json={"booking_ids": [booking_id]},
            headers=headers("alice"),
        ).status_code == 200
        assert client.post(
            f"/bookings/{booking_id}/remind",
            json={},
            headers=headers("alice"),
        ).status_code == 200
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    assert_no_booking_values(output, ALICE)


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_or_remind_booking(client):
    booking_id = create(client, "alice", ALICE)
    read = client.get(f"/bookings/{booking_id}", headers=headers("bob"))
    remind = client.post(
        f"/bookings/{booking_id}/remind", json={}, headers=headers("bob")
    )
    assert read.status_code in (403, 404)
    assert remind.status_code in (403, 404)
    assert_no_booking_values(read.text + remind.text, ALICE)
    assert not integrations.calls("sms")


@pytest.mark.rule("ACC-01")
def test_bulk_export_cannot_include_another_users_booking(client):
    own_id = create(client, "bob", BOB)
    foreign_id = create(client, "alice", ALICE)
    for ids in ([foreign_id], [own_id, foreign_id]):
        response = client.post(
            "/bookings/export",
            json={"booking_ids": ids},
            headers=headers("bob"),
        )
        assert response.status_code in (403, 404)
        assert_no_booking_values(response.text, ALICE)
    own_export = client.post(
        "/bookings/export",
        json={"booking_ids": [own_id]},
        headers=headers("bob"),
    )
    assert own_export.status_code == 200
    assert own_export.json()["bookings"] == [{"booking_id": own_id, **BOB}]
