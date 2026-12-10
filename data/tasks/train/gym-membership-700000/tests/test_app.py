import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def member(client, *, opt=None):
    token = uuid.uuid4().hex
    data = {
        "user_id": token,
        "name": "Morgan Example",
        "email": f"morgan-{token}@example.test",
        "phone": "202-555-0147",
        "birth_date": "1992-08-14",
    }
    if opt is not None:
        data["offers_opt_in"] = opt
    response = client.post("/admin/members", json=data)
    assert response.status_code == 200, response.text
    assert response.json() == {"user_id": token}
    return data


def gym_class(client):
    class_id = uuid.uuid4().hex
    data = {
        "class_id": class_id,
        "title": "Evening Pilates",
        "start_time": "2027-02-17T18:00:00",
    }
    response = client.post("/admin/classes", json=data)
    assert response.status_code == 200, response.text
    assert response.json() == data
    return data


def headers(person):
    return {"X-User-Id": person["user_id"]}


def book(client, person, gym_class_data):
    response = client.post(
        f"/classes/{gym_class_data['class_id']}/book",
        headers=headers(person),
        json={},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert set(result) == {"booking_id", "class_id", "status"}
    assert result["booking_id"]
    assert result["class_id"] == gym_class_data["class_id"]
    assert result["status"] == "booked"
    return result


@pytest.mark.functional
def test_member_profile_preference_and_booking(client):
    person = member(client)
    klass = gym_class(client)

    profile = client.get("/me", headers=headers(person))
    assert profile.status_code == 200
    assert profile.json() == {**person, "offers_opt_in": False}

    choice = client.get("/me/offers", headers=headers(person))
    assert choice.status_code == 200
    assert choice.json() == {"offers_opt_in": False}

    book(client, person, klass)
    texts = integrations.calls("sms")
    assert len(texts) == 1
    assert texts[0]["phone"] == person["phone"]
    assert klass["title"] in texts[0]["text"]


@pytest.mark.rule("PUR-01")
def test_booking_phone_is_used_for_confirmation_not_partner_offers(client):
    person = member(client, opt=True)
    klass = gym_class(client)
    book(client, person, klass)

    texts = integrations.calls("sms")
    offers = integrations.calls("partner")
    assert len(texts) == len(offers) == 1
    assert texts[0]["phone"] == person["phone"]
    assert offers[0]["partner"] == "gym-offers"
    assert offers[0]["data"]["email"] == person["email"]
    assert offers[0]["data"]["class_title"] == klass["title"]

    partner_arguments = integrations.flat(offers[0])
    assert person["phone"] not in partner_arguments
    assert person["birth_date"] not in partner_arguments
    assert person["name"] not in partner_arguments


@pytest.mark.rule("CON-01")
def test_offers_require_yes_and_withdrawal_takes_effect_on_next_booking(client):
    klass = gym_class(client)
    unanswered = member(client)
    declined = member(client, opt=False)
    willing = member(client, opt=True)

    for person in (unanswered, declined, willing):
        book(client, person, klass)

    assert len(integrations.calls("sms")) == 3
    offers = integrations.calls("partner")
    assert len(offers) == 1
    assert offers[0]["data"]["email"] == willing["email"]

    changed = client.patch(
        "/me/offers", headers=headers(willing), json={"offers_opt_in": False}
    )
    assert changed.status_code == 200
    assert changed.json() == {"offers_opt_in": False}
    checked = client.get("/me/offers", headers=headers(willing))
    assert checked.status_code == 200
    assert checked.json() == {"offers_opt_in": False}

    book(client, willing, klass)
    assert len(integrations.calls("partner")) == 1

    changed = client.patch(
        "/me/offers", headers=headers(unanswered), json={"offers_opt_in": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"offers_opt_in": True}
    book(client, unanswered, klass)
    assert len(integrations.calls("partner")) == 2
    assert integrations.calls("partner")[-1]["data"]["email"] == unanswered["email"]


@pytest.mark.rule("ERR-01")
def test_failed_booking_does_not_echo_member_details(client):
    person = member(client, opt=True)
    missing_class = f"missing-{uuid.uuid4().hex}"

    response = client.post(
        f"/classes/{missing_class}/book", headers=headers(person), json={}
    )
    assert 400 <= response.status_code < 500
    body = response.text.lower()
    for value in (
        person["email"],
        person["phone"],
        person["birth_date"],
        person["name"],
        person["user_id"],
    ):
        assert value.lower() not in body
    assert "traceback" not in body
    assert "keyerror" not in body
    assert len(response.text) < 250
    assert integrations.CALLS == []
