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
    return {"X-User-Id": str(uuid.uuid4())}


def signup(headers, *, choice="omitted", label=None):
    label = label or uuid.uuid4().hex[:10]
    body = {
        "full_name": "Employee " + label,
        "tax_ssn": "999-88-" + label,
        "payroll_account": "PAYROLL-" + label,
        "home_address": "42 Example Way " + label,
        "work_email": label + "@example.test",
        "reminder_phone": "555-010-" + label,
    }
    if choice != "omitted":
        body["partner_offers"] = choice
    response = client.post("/signup", headers=headers, json=body)
    assert response.status_code == 200
    assert isinstance(response.json()["id"], int)
    return body, response.json()["id"]


@pytest.mark.functional
def test_signup_arrival_and_preference_routes():
    headers = identity()
    person, record_id = signup(headers, choice=False)
    assert record_id > 0

    response = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.post("/me/arrival", headers=headers, json={"office": "North"})
    assert response.status_code == 200
    assert response.json() == {"confirmed": True, "office": "North"}
    assert any(
        c["phone"] == person["reminder_phone"]
        for c in integrations.calls("sms")
    )


@pytest.mark.functional
def test_admin_route_and_status_codes():
    headers = identity()
    person, _ = signup(headers, choice=True)
    response = client.post("/admin/offers/run", json={})
    assert response.status_code == 200
    assert isinstance(response.json()["sent"], int)
    assert response.json()["sent"] >= 1
    assert any(
        c["data"]["work_email"] == person["work_email"]
        for c in integrations.calls("partner")
    )

    absent = identity()
    assert client.post(
        "/me/arrival", headers=absent, json={"office": "North"}
    ).status_code == 404
    assert client.put(
        "/me/preferences", headers=absent, json={"partner_offers": False}
    ).status_code == 404

    assert client.post("/signup", headers=headers, json=person).status_code == 400
    assert client.post(
        "/me/arrival", headers=headers, json={"office": "North"}
    ).status_code == 200
    assert client.post(
        "/me/arrival", headers=headers, json={"office": "North"}
    ).status_code == 400

    assert client.post(
        "/signup", headers=identity(), json={"full_name": "Incomplete"}
    ).status_code == 422
    assert client.post(
        "/me/arrival", headers=headers, json={"office": 123}
    ).status_code == 422
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "perhaps"}
    ).status_code == 422
    assert client.post("/admin/offers/run", json=[]).status_code == 422


@pytest.mark.functional
def test_reminder_is_a_service_message_after_no_or_withdrawal():
    no_headers = identity()
    no_person, _ = signup(no_headers, choice=False)
    yes_headers = identity()
    withdrawn_person, _ = signup(yes_headers, choice=True)
    response = client.put(
        "/me/preferences", headers=yes_headers, json={"partner_offers": False}
    )
    assert response.status_code == 200

    for headers in (no_headers, yes_headers):
        response = client.post(
            "/me/arrival", headers=headers, json={"office": "West"}
        )
        assert response.status_code == 200

    phones = {c["phone"] for c in integrations.calls("sms")}
    assert no_person["reminder_phone"] in phones
    assert withdrawn_person["reminder_phone"] in phones


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_immediate_withdrawal_do_not_receive_offers():
    unanswered, unanswered_id = signup(identity())
    no_person, no_id = signup(identity(), choice=False)

    withdrawing_headers = identity()
    withdrawing, withdrawing_id = signup(withdrawing_headers, choice=True)
    remaining, remaining_id = signup(identity(), choice=True)

    assert client.put(
        "/me/preferences",
        headers=withdrawing_headers,
        json={"partner_offers": False},
    ).status_code == 200

    integrations.CALLS.clear()
    response = client.post("/admin/offers/run", json={})
    assert response.status_code == 200

    shared_emails = {
        c["data"].get("work_email") for c in integrations.calls("partner")
    }
    tracked_ids = {
        c["properties"].get("person_id")
        for c in integrations.calls("analytics")
        if isinstance(c.get("properties"), dict)
    }
    assert remaining["work_email"] in shared_emails
    assert remaining_id in tracked_ids
    for person, record_id in (
        (unanswered, unanswered_id),
        (no_person, no_id),
        (withdrawing, withdrawing_id),
    ):
        assert person["work_email"] not in shared_emails
        assert record_id not in tracked_ids


@pytest.mark.rule("PUR-01")
def test_outside_services_get_fields_for_their_respective_jobs():
    headers = identity()
    person, record_id = signup(headers, choice=True)
    integrations.CALLS.clear()

    assert client.post(
        "/me/arrival", headers=headers, json={"office": "South"}
    ).status_code == 200
    assert client.post("/admin/offers/run", json={}).status_code == 200

    messages = [
        c for c in integrations.calls("sms")
        if c["phone"] == person["reminder_phone"]
    ]
    assert len(messages) == 1
    assert "tomorrow" in messages[0]["text"].lower()

    offers = [
        c for c in integrations.calls("partner")
        if c["data"].get("work_email") == person["work_email"]
    ]
    assert len(offers) == 1
    assert offers[0]["partner"] == "welcome_offers"
    assert offers[0]["data"] == {
        "full_name": person["full_name"],
        "work_email": person["work_email"],
    }

    events = [
        c for c in integrations.calls("analytics")
        if isinstance(c.get("properties"), dict)
        and c["properties"].get("person_id") == record_id
    ]
    assert len(events) == 1
    assert events[0]["event"] == "partner_offer_sent"
    assert events[0]["properties"] == {"person_id": record_id}

    unrelated_values = (
        person["tax_ssn"],
        person["payroll_account"],
        person["home_address"],
        person["reminder_phone"],
    )
    for call in integrations.calls("partner") + integrations.calls("analytics"):
        assert not any(value in integrations.flat(call) for value in unrelated_values)
    for message in messages:
        assert not any(value in message["text"] for value in unrelated_values)
