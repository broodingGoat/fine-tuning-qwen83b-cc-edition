import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
_counter = 0


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def new_user():
    global _counter
    _counter += 1
    n = _counter
    return {
        "user": f"queue-user-{n}",
        "entry": {
            "username": f"member-{n}",
            "ip_address": f"192.0.2.{n}",
            "message_text": f"Queue message token {n}",
            "alert_phone": f"+1-202-555-{n:04d}",
            "offer_email": f"offers-{n}@example.test",
        },
    }


def create(person):
    response = client.post(
        "/me/entries", json=person["entry"],
        headers={"X-User-Id": person["user"]},
    )
    assert response.status_code == 200
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


def preference(person, choice):
    return client.put(
        "/me/preferences",
        json={"partner_offers": choice},
        headers={"X-User-Id": person["user"]},
    )


def send_offers():
    return client.post(
        "/admin/offers/send",
        json={"subject": "This week's offer", "body": "See the new offer."},
    )


def emails_to(address):
    return [
        call for call in integrations.calls("email")
        if call["to"] == address
    ]


@pytest.mark.functional
def test_route_successes_and_outcome_alert():
    person = new_user()
    entry_id = create(person)
    response = preference(person, True)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = send_offers()
    assert response.status_code == 200
    assert isinstance(response.json()["sent"], int)
    assert emails_to(person["entry"]["offer_email"])

    response = client.post(
        f"/admin/entries/{entry_id}/resolve",
        json={"decision": "approved"},
    )
    assert response.status_code == 200
    assert response.json() == {"id": entry_id, "decision": "approved"}
    assert any(
        call["phone"] == person["entry"]["alert_phone"]
        for call in integrations.calls("sms")
    )


@pytest.mark.functional
def test_unknown_id_and_already_resolved():
    response = client.post(
        "/admin/entries/987654321/resolve", json={"decision": "rejected"}
    )
    assert response.status_code == 404

    entry_id = create(new_user())
    assert client.post(
        f"/admin/entries/{entry_id}/resolve",
        json={"decision": "rejected"},
    ).status_code == 200
    response = client.post(
        f"/admin/entries/{entry_id}/resolve",
        json={"decision": "approved"},
    )
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_validation_and_fixed_values():
    person = new_user()
    headers = {"X-User-Id": person["user"]}
    entry_id = create(person)

    cases = [
        client.post("/me/entries", json={"username": "partial"}, headers=headers),
        client.put("/me/preferences", json={"partner_offers": "yes"}, headers=headers),
        client.post(f"/admin/entries/{entry_id}/resolve", json={}),
        client.post("/admin/offers/send", json={"subject": 42, "body": "Offer"}),
    ]
    for response in cases:
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)

    response = client.post(
        f"/admin/entries/{entry_id}/resolve",
        json={"decision": "pending"},
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "decision must be one of: approved, rejected"
    }


@pytest.mark.rule("CON-01")
def test_no_answer_no_and_immediate_withdrawal():
    unanswered, declined, changed = new_user(), new_user(), new_user()
    for person in (unanswered, declined, changed):
        create(person)

    assert preference(declined, False).status_code == 200
    assert preference(changed, True).status_code == 200

    assert send_offers().status_code == 200
    assert not emails_to(unanswered["entry"]["offer_email"])
    assert not emails_to(declined["entry"]["offer_email"])
    assert len(emails_to(changed["entry"]["offer_email"])) == 1

    response = preference(changed, False)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": False}
    assert send_offers().status_code == 200
    assert not emails_to(unanswered["entry"]["offer_email"])
    assert not emails_to(declined["entry"]["offer_email"])
    assert len(emails_to(changed["entry"]["offer_email"])) == 1


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs():
    person = new_user()
    entry_id = create(person)
    assert preference(person, True).status_code == 200
    assert send_offers().status_code == 200
    assert client.post(
        f"/admin/entries/{entry_id}/resolve",
        json={"decision": "rejected"},
    ).status_code == 200

    entry = person["entry"]
    offer_calls = emails_to(entry["offer_email"])
    assert offer_calls
    for call in offer_calls:
        text = integrations.flat(call)
        for value in (entry["alert_phone"], entry["ip_address"],
                      entry["message_text"], entry["username"]):
            assert value not in text

    alerts = [
        call for call in integrations.calls("sms")
        if call["phone"] == entry["alert_phone"]
    ]
    assert alerts
    for call in alerts:
        text = integrations.flat(call)
        for value in (entry["offer_email"], entry["ip_address"],
                      entry["message_text"], entry["username"]):
            assert value not in text


@pytest.mark.rule("ERR-01")
def test_error_responses_do_not_echo_submitted_details():
    person = new_user()
    entry_id = create(person)
    secret = "private-555-0199@example.test"

    responses = [
        client.post(
            "/me/entries",
            json={**person["entry"], "alert_phone": [secret]},
            headers={"X-User-Id": person["user"]},
        ),
        client.put(
            "/me/preferences",
            json={"partner_offers": secret},
            headers={"X-User-Id": person["user"]},
        ),
        client.post(
            "/admin/offers/send",
            json={"subject": secret, "body": 17},
        ),
        client.post(
            f"/admin/entries/{entry_id}/resolve",
            json={"decision": secret},
        ),
        client.post(
            "/admin/entries/987654321/resolve",
            json={"decision": "approved"},
        ),
    ]
    assert [r.status_code for r in responses] == [422, 422, 422, 400, 404]
    for response in responses:
        assert isinstance(response.json().get("error"), str)
        assert secret not in response.text
        assert "Traceback" not in response.text
        assert len(response.text) < 200
