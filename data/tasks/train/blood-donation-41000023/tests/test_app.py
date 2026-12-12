import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def donor_payload(**changes):
    tag = uuid.uuid4().hex[:12]
    data = {
        "donor_name": f"Sample Donor {tag}",
        "blood_type": "AB-",
        "date_of_birth": "1992-04-17",
        "email": f"donor-{tag}@example.test",
        "appointment_phone": f"555-010-{tag}",
        "offers_phone": f"555-020-{tag}",
    }
    data.update(changes)
    return data


def signup(client, headers, **changes):
    response = client.post("/donors", headers=headers, json=donor_payload(**changes))
    assert response.status_code == 201, response.text
    assert isinstance(response.json()["donor_id"], str)
    return response.json()["donor_id"]


@pytest.mark.functional
def test_routes_and_status_codes(client):
    headers = identity()
    signup(client, headers, partner_offers="yes")
    choice = client.get("/me/partner-offers", headers=headers)
    assert choice.status_code == 200
    assert choice.json() == {"partner_offers": "yes"}

    booked = client.post(
        "/me/appointments",
        headers=headers,
        json={"appointment_day": "2027-01-12", "location": "Central donation centre"},
    )
    assert booked.status_code == 201
    appointment_id = booked.json()["appointment_id"]
    assert isinstance(appointment_id, str)
    details = client.get(f"/me/appointments/{appointment_id}", headers=headers)
    assert details.status_code == 200
    assert details.json() == {
        "appointment_id": appointment_id,
        "appointment_day": "2027-01-12",
        "location": "Central donation centre",
    }
    assert len(integrations.calls("email")) == 1

    sent = client.post(
        "/admin/partner-offers/send", json={"campaign_text": "Visit our donor fair"}
    )
    assert sent.status_code == 200
    assert isinstance(sent.json()["sent"], int)
    assert sent.json()["sent"] >= 1

    withdrawn = client.delete("/me/partner-offers", headers=headers)
    assert withdrawn.status_code == 204
    assert withdrawn.content == b""
    choice = client.get("/me/partner-offers", headers=headers)
    assert choice.status_code == 200
    assert choice.json() == {"partner_offers": "no"}


@pytest.mark.functional
def test_errors(client):
    headers = identity()
    assert client.get("/me/appointments/missing", headers=headers).status_code == 404
    assert client.get("/me/partner-offers", headers=headers).status_code == 404
    assert client.delete("/me/partner-offers", headers=headers).status_code == 404
    assert client.post(
        "/me/appointments",
        headers=headers,
        json={"appointment_day": "2027-01-12", "location": "Central"},
    ).status_code == 404

    assert client.post(
        "/donors", headers=headers, json={"donor_name": "Only"}
    ).status_code == 422
    bad_type = client.post(
        "/donors", headers=headers, json=donor_payload(blood_type="unknown")
    )
    assert bad_type.status_code == 422
    assert bad_type.json() == {"error": "invalid blood_type"}
    bad_choice = client.post(
        "/donors", headers=headers, json=donor_payload(partner_offers="maybe")
    )
    assert bad_choice.status_code == 422
    assert bad_choice.json() == {"error": "invalid partner_offers"}
    assert client.post(
        "/donors", headers=headers, json=donor_payload(appointment_phone=123)
    ).status_code == 422

    signup(client, headers)
    assert client.post(
        "/donors", headers=headers, json=donor_payload()
    ).status_code == 409
    assert client.post(
        "/me/appointments",
        headers=headers,
        json={"appointment_day": 12, "location": "Central"},
    ).status_code == 422
    assert client.post(
        "/admin/partner-offers/send", json={"campaign_text": 12}
    ).status_code == 422
    booked = client.post(
        "/me/appointments",
        headers=headers,
        json={"appointment_day": "2027-01-12", "location": "Central"},
    )
    assert booked.status_code == 201
    assert client.post(
        "/me/appointments",
        headers=headers,
        json={"appointment_day": "2027-01-13", "location": "Central"},
    ).status_code == 409
    other = identity()
    signup(client, other)
    assert client.get(
        f"/me/appointments/{booked.json()['appointment_id']}", headers=other
    ).status_code == 404


@pytest.mark.functional
def test_confirmation_still_sent_without_partner_offers(client):
    for choice in ("no", "withdraw"):
        headers = identity()
        signup(client, headers, partner_offers="yes" if choice == "withdraw" else "no")
        if choice == "withdraw":
            assert client.delete("/me/partner-offers", headers=headers).status_code == 204
        integrations.CALLS.clear()
        response = client.post(
            "/me/appointments",
            headers=headers,
            json={"appointment_day": "2027-02-08", "location": "West donation centre"},
        )
        assert response.status_code == 201
        emails = integrations.calls("email")
        assert len(emails) == 1
        assert "2027-02-08" in emails[0]["body"]
        assert "West donation centre" in emails[0]["body"]


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_are_excluded_on_next_run(client):
    people = []
    for choice in (None, "no", "yes", "yes"):
        headers = identity()
        payload = donor_payload(**({} if choice is None else {"partner_offers": choice}))
        assert client.post("/donors", headers=headers, json=payload).status_code == 201
        people.append((headers, payload))

    unanswered = client.get("/me/partner-offers", headers=people[0][0])
    assert unanswered.status_code == 200
    assert unanswered.json() == {"partner_offers": "unanswered"}
    assert client.delete("/me/partner-offers", headers=people[2][0]).status_code == 204

    integrations.CALLS.clear()
    response = client.post(
        "/admin/partner-offers/send",
        json={"campaign_text": "Donor event this weekend"},
    )
    assert response.status_code == 200
    sms = integrations.calls("sms")
    partner = integrations.calls("partner")
    included = people[3][1]
    assert sum(call["phone"] == included["offers_phone"] for call in sms) == 1
    assert sum(
        included["offers_phone"] in integrations.flat(call) for call in partner
    ) == 1
    for _, excluded in people[:3]:
        assert all(
            excluded["offers_phone"] not in integrations.flat(call)
            and excluded["donor_name"] not in integrations.flat(call)
            for call in sms + partner
        )


@pytest.mark.rule("PUR-01")
def test_outside_services_get_data_for_their_jobs(client):
    headers = identity()
    data = donor_payload(
        donor_name="Distinct Donor Cedar",
        date_of_birth="1986-09-23",
        appointment_phone="555-011-7734",
        offers_phone="555-022-8815",
        partner_offers="yes",
    )
    assert client.post("/donors", headers=headers, json=data).status_code == 201
    assert client.post(
        "/me/appointments",
        headers=headers,
        json={"appointment_day": "2027-03-14", "location": "East donation centre"},
    ).status_code == 201
    assert client.post(
        "/admin/partner-offers/send",
        json={"campaign_text": "Donor fair on Saturday"},
    ).status_code == 200

    emails = [c for c in integrations.calls("email") if c["to"] == data["email"]]
    sms = [c for c in integrations.calls("sms") if c["phone"] == data["offers_phone"]]
    partner = [
        c for c in integrations.calls("partner")
        if data["offers_phone"] in integrations.flat(c)
    ]
    assert len(emails) == len(sms) == len(partner) == 1
    assert data["donor_name"] in integrations.flat(partner[0])
    for call in integrations.CALLS:
        text = integrations.flat(call)
        assert data["appointment_phone"] not in text
        assert data["date_of_birth"] not in text
        assert data["blood_type"] not in text
    assert data["email"] not in integrations.flat(sms[0])
    assert data["email"] not in integrations.flat(partner[0])
    assert data["donor_name"] not in integrations.flat(sms[0])
