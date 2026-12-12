import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
serial = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def signup(choice="yes"):
    n = next(serial)
    body = {
        "email": f"reader{n}@example.test",
        "name": f"Reader {n}",
        "interests": [f"topic-{n}"],
        "reminder_phone": f"+1-202-555-{n:04d}",
        "offer_phone": f"+1-303-555-{n:04d}",
    }
    if choice is not None:
        body["offer_updates"] = choice
    response = client.post("/signup", json=body)
    assert response.status_code == 200
    assert isinstance(response.json().get("id"), str)
    return response.json()["id"], body


def headers(user_id):
    return {"X-User-Id": user_id}


@pytest.mark.functional
def test_success_path_of_each_route():
    user_id, person = signup()
    edition = f"December-{next(serial)}"
    reminder = client.post(
        "/me/edition/remind", headers=headers(user_id), json={"edition": edition}
    )
    assert reminder.status_code == 200
    assert reminder.json() == {"edition": edition, "status": "sent"}
    assert any(
        call["phone"] == person["reminder_phone"] and edition in call["text"]
        for call in integrations.calls("sms")
    )

    withdrawal = client.post("/me/offer_updates/withdraw", headers=headers(user_id))
    assert withdrawal.status_code == 200
    assert withdrawal.json() == {"offer_updates": "no"}

    run = client.post("/admin/offers/run")
    assert run.status_code == 200
    assert set(run.json()) == {"texts_sent", "partners_shared"}
    assert all(isinstance(value, int) for value in run.json().values())


@pytest.mark.functional
def test_bad_inputs_unknown_id_and_repeat_reminder():
    assert client.post("/signup", json={"name": "Incomplete"}).status_code == 400
    _, person = signup("no")
    response = client.post("/signup", json=dict(person, offer_updates="maybe"))
    assert response.status_code == 422
    assert response.json() == {"error": "invalid offer_updates"}

    assert client.post(
        "/me/edition/remind",
        headers=headers("unknown-user-999999"),
        json={"edition": "April"},
    ).status_code == 404
    assert client.post(
        "/me/offer_updates/withdraw", headers=headers("unknown-user-999999")
    ).status_code == 404

    user_id, _ = signup("no")
    assert client.post(
        "/me/edition/remind", headers=headers(user_id), json={"edition": 12}
    ).status_code == 400
    assert client.post(
        "/me/edition/remind", json={"edition": "April"}
    ).status_code == 400
    assert client.post("/me/offer_updates/withdraw").status_code == 400

    def request_reminder():
        return client.post(
            "/me/edition/remind", headers=headers(user_id), json={"edition": "April"}
        )

    assert request_reminder().status_code == 200
    assert request_reminder().status_code == 409


@pytest.mark.functional
def test_service_message_still_goes_to_no_and_withdrawn_subscribers():
    no_id, no_person = signup("no")
    withdrawn_id, withdrawn_person = signup("yes")
    assert client.post(
        "/me/offer_updates/withdraw", headers=headers(withdrawn_id)
    ).status_code == 200

    for user_id, person in ((no_id, no_person), (withdrawn_id, withdrawn_person)):
        edition = f"Service-{next(serial)}"
        result = client.post(
            "/me/edition/remind", headers=headers(user_id), json={"edition": edition}
        )
        assert result.status_code == 200
        assert any(
            call["phone"] == person["reminder_phone"] and edition in call["text"]
            for call in integrations.calls("sms")
        )


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_immediate_withdrawal_stop_optional_calls():
    _, unanswered = signup(None)
    _, declined = signup("no")
    withdrawn_id, withdrawn = signup("yes")
    _, consenting = signup("yes")

    first = client.post("/admin/offers/run")
    assert first.status_code == 200
    assert any(
        call["phone"] == withdrawn["offer_phone"]
        for call in integrations.calls("sms")
    )

    assert client.post(
        "/me/offer_updates/withdraw", headers=headers(withdrawn_id)
    ).status_code == 200
    integrations.CALLS.clear()
    second = client.post("/admin/offers/run")
    assert second.status_code == 200

    sms_targets = {call["phone"] for call in integrations.calls("sms")}
    partner_emails = {
        call["data"].get("email")
        for call in integrations.calls("partner")
        if isinstance(call.get("data"), dict)
    }
    for person in (unanswered, declined, withdrawn):
        assert person["offer_phone"] not in sms_targets
        assert person["email"] not in partner_emails
    assert consenting["offer_phone"] in sms_targets
    assert consenting["email"] in partner_emails


@pytest.mark.rule("PUR-01")
def test_reminder_contact_stays_with_reminder_service():
    user_id, person = signup("yes")
    integrations.CALLS.clear()
    edition = f"Requested-{next(serial)}"
    assert client.post(
        "/me/edition/remind", headers=headers(user_id), json={"edition": edition}
    ).status_code == 200
    assert client.post("/admin/offers/run").status_code == 200

    assert any(
        call["phone"] == person["reminder_phone"] and edition in call["text"]
        for call in integrations.calls("sms")
    )
    assert any(
        call["phone"] == person["offer_phone"]
        for call in integrations.calls("sms")
    )
    assert any(
        call["data"].get("email") == person["email"]
        for call in integrations.calls("partner")
        if isinstance(call.get("data"), dict)
    )

    for call in integrations.calls("partner"):
        payload = integrations.flat(call)
        assert person["reminder_phone"] not in payload
        assert person["offer_phone"] not in payload
    for call in integrations.calls("sms"):
        if call["phone"] == person["offer_phone"]:
            assert person["reminder_phone"] not in integrations.flat(call)
