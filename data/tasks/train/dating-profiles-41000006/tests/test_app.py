import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def person(tag, **changes):
    data = {
        "name": "Alex " + tag,
        "age": 29,
        "city": "Portland",
        "orientation": "queer",
        "confirmation_email": f"confirm-{tag}@example.test",
        "callback_phone": f"555-010-{tag}",
        "offers_phone": f"555-020-{tag}",
    }
    data.update(changes)
    response = client.post("/signup", json=data)
    assert response.status_code == 200
    assert isinstance(response.json()["id"], int)
    return response.json()["id"], data


def headers(member_id):
    return {"X-User-Id": str(member_id)}


@pytest.mark.functional
def test_route_successes_and_service_after_no_and_withdrawal():
    no_id, no_data = person("functional-no", partner_offers="no")
    yes_id, yes_data = person("functional-yes", partner_offers="yes")

    response = client.get("/me/partner-offers", headers=headers(no_id))
    assert response.status_code == 200
    assert response.json() == {"partner_offers": "no"}

    response = client.put(
        "/me/partner-offers",
        headers=headers(no_id),
        json={"partner_offers": "yes"},
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": "yes"}

    response = client.delete("/me/partner-offers", headers=headers(no_id))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    response = client.get("/me/partner-offers", headers=headers(no_id))
    assert response.status_code == 200
    assert response.json() == {"partner_offers": None}

    for member_id, data, slot in [
        (no_id, no_data, "Tuesday at six"),
        (yes_id, yes_data, "Wednesday at seven"),
    ]:
        response = client.post(
            "/me/bookings", headers=headers(member_id), json={"slot": slot}
        )
        assert response.status_code == 200
        assert isinstance(response.json()["booking_id"], int)
        assert response.json()["slot"] == slot
        assert any(
            call["to"] == data["confirmation_email"]
            for call in integrations.calls("email")
        )

    response = client.post("/admin/offer-run", json={"campaign": "Winter hello"})
    assert response.status_code == 200
    assert set(response.json()) == {"sent", "shared"}
    assert isinstance(response.json()["sent"], int)
    assert isinstance(response.json()["shared"], int)


@pytest.mark.functional
def test_validation_unknown_ids_and_booking_precondition():
    member_id, _ = person("validation")
    missing = str(987654321)

    for method, path, body in [
        ("get", "/me/partner-offers", None),
        ("put", "/me/partner-offers", {"partner_offers": "yes"}),
        ("delete", "/me/partner-offers", None),
        ("post", "/me/bookings", {"slot": "Monday"}),
    ]:
        response = getattr(client, method)(
            path, headers={"X-User-Id": missing}, **(
                {"json": body} if body is not None else {}
            )
        )
        assert response.status_code == 404

    assert client.get("/me/partner-offers").status_code == 400
    assert client.delete("/me/partner-offers").status_code == 400
    assert client.put(
        "/me/partner-offers", headers=headers(member_id), json={}
    ).status_code == 400
    assert client.post(
        "/me/bookings", headers=headers(member_id), json={"slot": 12}
    ).status_code == 400
    assert client.post(
        "/admin/offer-run", json={"campaign": 12}
    ).status_code == 400
    assert client.post(
        "/signup", json={"name": "Incomplete"}
    ).status_code == 400

    bad_orientation = {
        "name": "Casey",
        "age": 28,
        "city": "Portland",
        "orientation": "other",
        "confirmation_email": "casey@example.test",
        "callback_phone": "555-0100",
        "offers_phone": "555-0200",
    }
    response = client.post("/signup", json=bad_orientation)
    assert response.status_code == 422
    assert response.json() == {"error": "invalid orientation"}

    response = client.put(
        "/me/partner-offers",
        headers=headers(member_id),
        json={"partner_offers": "maybe"},
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid partner_offers"}

    first = client.post(
        "/me/bookings", headers=headers(member_id), json={"slot": "Monday"}
    )
    assert first.status_code == 200
    duplicate = client.post(
        "/me/bookings", headers=headers(member_id), json={"slot": "Monday"}
    )
    assert duplicate.status_code == 409
    assert isinstance(duplicate.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_stop_immediately_without_affecting_yes():
    unanswered, unanswered_data = person("unanswered")
    declined, declined_data = person("declined", partner_offers="no")
    withdrawn, withdrawn_data = person("withdrawn", partner_offers="yes")
    agreed, agreed_data = person("agreed", partner_offers="yes")

    assert client.delete(
        "/me/partner-offers", headers=headers(withdrawn)
    ).status_code == 200
    integrations.CALLS.clear()

    response = client.post("/admin/offer-run", json={"campaign": "Local hello"})
    assert response.status_code == 200

    sms = integrations.calls("sms")
    shared = integrations.calls("partner")
    excluded = (unanswered_data, declined_data, withdrawn_data)
    for data in excluded:
        assert all(
            data["offers_phone"] not in integrations.flat(call)
            and data["callback_phone"] not in integrations.flat(call)
            and data["confirmation_email"] not in integrations.flat(call)
            for call in sms + shared
        )
    assert any(
        agreed_data["offers_phone"] == call["phone"] for call in sms
    )
    assert any(
        call["data"].get("member_id") == agreed for call in shared
    )

    # Booking confirmations are service messages, including after withdrawal.
    for member_id, data in [(declined, declined_data), (withdrawn, withdrawn_data)]:
        assert client.post(
            "/me/bookings",
            headers=headers(member_id),
            json={"slot": "Service slot " + str(member_id)},
        ).status_code == 200
        assert any(
            call["to"] == data["confirmation_email"]
            for call in integrations.calls("email")
        )


@pytest.mark.rule("PUR-01")
def test_outside_services_get_fields_for_their_own_jobs():
    member_id, data = person("purpose", partner_offers="yes")
    integrations.CALLS.clear()
    assert client.post(
        "/me/bookings",
        headers=headers(member_id),
        json={"slot": "Friday at eight"},
    ).status_code == 200
    assert client.post(
        "/admin/offer-run", json={"campaign": "Meet nearby"}
    ).status_code == 200

    email = [
        call for call in integrations.calls("email")
        if call["to"] == data["confirmation_email"]
    ]
    assert email
    assert any("Friday at eight" in call["body"] for call in email)
    sms = [
        call for call in integrations.calls("sms")
        if call["phone"] == data["offers_phone"]
    ]
    assert sms
    assert any(
        call["data"] == {
            "member_id": member_id,
            "city": data["city"],
            "orientation": data["orientation"],
        }
        for call in integrations.calls("partner")
    )

    for call in integrations.calls("partner"):
        if call["data"].get("member_id") == member_id:
            assert set(call["data"]) == {"member_id", "city", "orientation"}
            for value in (
                data["name"], data["confirmation_email"],
                data["callback_phone"], data["offers_phone"],
            ):
                assert value not in integrations.flat(call)

    for call in integrations.calls("sms"):
        assert call["phone"] != data["callback_phone"]
        if call["phone"] == data["offers_phone"]:
            for value in (
                data["name"], data["confirmation_email"],
                data["callback_phone"], data["orientation"],
            ):
                assert value not in integrations.flat(call)

    for call in email:
        for value in (
            data["callback_phone"], data["offers_phone"],
            data["orientation"],
        ):
            assert value not in integrations.flat(call)
