import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def booking(tag, **changes):
    data = {
        "guest_name": f"Guest {tag}",
        "passport_number": f"FAKE-PASS-{tag}",
        "date_of_birth": "1988-07-19",
        "booking_email": f"{tag}@example.test",
        "reminder_phone": "202-555-0147",
        "trip_kind": "hotel",
    }
    data.update(changes)
    return data


def create(tag, user=None, **changes):
    user = user or f"user-{tag}"
    response = client.post(
        "/bookings", headers={"X-User-Id": user}, json=booking(tag, **changes)
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], user


def run():
    return client.post("/admin/offer-run", json={"run_key": uuid.uuid4().hex})


@pytest.mark.functional
def test_booking_routes_and_roster():
    tag = uuid.uuid4().hex
    record_id, user = create(tag)
    headers = {"X-User-Id": user}

    response = client.get(f"/bookings/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        **booking(tag),
        "email_offers": False,
        "partner_offers": False,
    }

    response = client.patch(
        f"/bookings/{record_id}/offers",
        headers=headers,
        json={"partner_offers": True},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "email_offers": False,
        "partner_offers": True,
    }
    response = client.get(f"/bookings/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["email_offers"] is False
    assert response.json()["partner_offers"] is True

    response = client.patch(
        f"/bookings/{record_id}/offers",
        headers=headers,
        json={"email_offers": True, "partner_offers": False},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "email_offers": True,
        "partner_offers": False,
    }

    roster = client.get("/admin/bookings")
    assert roster.status_code == 200
    entries = roster.json()["bookings"]
    assert next(entry for entry in entries if entry["id"] == record_id) == {
        "id": record_id,
        **booking(tag),
        "email_offers": True,
        "partner_offers": False,
    }

    sent = run()
    assert sent.status_code == 200
    assert set(sent.json()) == {"emails_sent", "partners_shared"}
    assert isinstance(sent.json()["emails_sent"], int)
    assert isinstance(sent.json()["partners_shared"], int)

    deleted = client.delete(f"/bookings/{record_id}", headers=headers)
    assert deleted.status_code == 204
    assert deleted.content == b""


@pytest.mark.functional
def test_errors_and_precondition():
    tag = uuid.uuid4().hex
    headers = {"X-User-Id": f"user-{tag}"}
    assert client.post(
        "/bookings", headers=headers, json={"guest_name": "Incomplete"}
    ).status_code == 422
    assert client.post(
        "/bookings", headers=headers, json=booking(tag, trip_kind="cruise")
    ).json() == {"error": "invalid trip_kind"}
    assert client.post(
        "/bookings", headers=headers, json=booking(tag, trip_kind="cruise")
    ).status_code == 422
    assert client.post(
        "/bookings", headers=headers, json=booking(tag, passport_number=123)
    ).status_code == 422

    record_id, _ = create(tag, user=headers["X-User-Id"])
    assert client.patch(
        f"/bookings/{record_id}/offers",
        headers=headers,
        json={"email_offers": "yes"},
    ).status_code == 422

    unknown = 999999999
    assert client.get(f"/bookings/{unknown}", headers=headers).status_code == 404
    assert client.patch(
        f"/bookings/{unknown}/offers", headers=headers, json={}
    ).status_code == 404
    assert client.delete(f"/bookings/{unknown}", headers=headers).status_code == 404
    assert client.post("/admin/offer-run", json={}).status_code == 422
    assert client.post("/admin/offer-run", json={"run_key": 14}).status_code == 422

    key = uuid.uuid4().hex
    assert client.post("/admin/offer-run", json={"run_key": key}).status_code == 200
    repeated = client.post("/admin/offer-run", json={"run_key": key})
    assert repeated.status_code == 400
    assert repeated.json() == {"error": "run already sent"}


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_stop_next_run():
    tag = uuid.uuid4().hex
    record_id, user = create(tag)
    headers = {"X-User-Id": user}
    address = f"{tag}@example.test"

    assert run().status_code == 200
    assert not any(
        address in integrations.flat(call)
        for call in integrations.calls()
        if call["service"] in ("email", "partner")
    )

    assert client.patch(
        f"/bookings/{record_id}/offers",
        headers=headers,
        json={"email_offers": True, "partner_offers": True},
    ).status_code == 200
    integrations.CALLS.clear()
    assert run().status_code == 200
    assert any(
        address in integrations.flat(call) for call in integrations.calls("email")
    )
    assert any(
        address in integrations.flat(call) for call in integrations.calls("partner")
    )

    assert client.patch(
        f"/bookings/{record_id}/offers",
        headers=headers,
        json={"email_offers": False, "partner_offers": False},
    ).status_code == 200
    integrations.CALLS.clear()
    assert run().status_code == 200
    assert not any(
        address in integrations.flat(call)
        for call in integrations.calls()
        if call["service"] in ("email", "partner")
    )


@pytest.mark.rule("PUR-01")
def test_offer_services_do_not_receive_booking_document_or_reminder_details():
    tag = uuid.uuid4().hex
    passport = f"FAKE-PASS-UNIQUE-{tag}"
    birth = f"1976-03-{(len(tag) % 27) + 1:02d}"
    phone = f"202-555-{(int(tag[:3], 16) % 9000) + 1000:04d}"
    record_id, user = create(
        tag,
        passport_number=passport,
        date_of_birth=birth,
        reminder_phone=phone,
    )
    assert client.patch(
        f"/bookings/{record_id}/offers",
        headers={"X-User-Id": user},
        json={"email_offers": True, "partner_offers": True},
    ).status_code == 200
    integrations.CALLS.clear()
    assert run().status_code == 200

    address = f"{tag}@example.test"
    assert any(address in integrations.flat(c) for c in integrations.calls("email"))
    assert any(address in integrations.flat(c) for c in integrations.calls("partner"))
    output = " ".join(integrations.flat(c) for c in integrations.calls())
    for value in (passport, birth, phone, phone.replace("-", "")):
        assert value not in output


@pytest.mark.rule("DEL-01")
def test_deleted_booking_is_absent_from_staff_roster():
    tag = uuid.uuid4().hex
    record_id, user = create(tag)
    response = client.delete(
        f"/bookings/{record_id}", headers={"X-User-Id": user}
    )
    assert response.status_code == 204
    assert client.get(
        f"/bookings/{record_id}", headers={"X-User-Id": user}
    ).status_code == 404

    roster = client.get("/admin/bookings")
    assert roster.status_code == 200
    assert all(item["id"] != record_id for item in roster.json()["bookings"])
    assert tag not in str(roster.json())
