import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": "resident-" + uuid.uuid4().hex}


def details(**changes):
    data = {
        "name": "Mira Example",
        "plate_number": "FAKE-713",
        "address": "17 Example Lane",
        "reminder_phone": "202-555-0137",
    }
    data.update(changes)
    return data


def signup(headers, **changes):
    response = client.post("/permits", headers=headers, json=details(**changes))
    assert response.status_code == 201
    assert set(response.json()) == {"permit_id"}
    return response.json()["permit_id"]


@pytest.mark.functional
def test_routes_and_service_for_no_and_withdrawn_choice():
    no_user = user()
    no_id = signup(no_user, research_surveys="no")
    assert client.get("/me/research-surveys", headers=no_user).json() == {
        "research_surveys": "no"
    }

    response = client.post(
        f"/permits/{no_id}/renewals",
        headers=no_user,
        json={"renewal_date": "2027-03-15"},
    )
    assert response.status_code == 200
    assert response.json() == {"permit_id": no_id, "renewal_date": "2027-03-15"}
    assert any(c["phone"] == "202-555-0137" for c in integrations.calls("sms"))

    withdrawn_user = user()
    withdrawn_id = signup(withdrawn_user, research_surveys="yes")
    response = client.delete("/me/research-surveys", headers=withdrawn_user)
    assert response.status_code == 204
    assert response.content == b""
    response = client.get("/me/research-surveys", headers=withdrawn_user)
    assert response.status_code == 200
    assert response.json() == {"research_surveys": None}

    integrations.CALLS.clear()
    response = client.post(
        f"/permits/{withdrawn_id}/renewals",
        headers=withdrawn_user,
        json={"renewal_date": "2027-03-16"},
    )
    assert response.status_code == 200
    assert len(integrations.calls("sms")) == 1

    response = client.post(
        "/admin/research-survey-run", json={"batch_name": "spring"}
    )
    assert response.status_code == 200
    assert set(response.json()) == {"sent"}
    assert response.json()["sent"] == len(integrations.calls("analytics"))


@pytest.mark.functional
def test_bad_input_unknown_id_and_precondition():
    h = user()
    assert client.post("/permits", headers=h, json=details(name=8)).status_code == 400
    assert client.post("/permits", headers=h, json={"name": "Mira"}).status_code == 400
    response = client.post(
        "/permits", headers=h, json=details(research_surveys="maybe")
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid research_surveys"}

    permit_id = signup(h)
    assert client.get("/me/research-surveys", headers=h).json() == {
        "research_surveys": None
    }
    assert client.post("/permits", headers=h, json=details()).status_code == 400
    assert client.post(
        "/permits/999999999/renewals",
        headers=h,
        json={"renewal_date": "2027-03-15"},
    ).status_code == 404
    assert client.post(
        f"/permits/{permit_id}/renewals", headers=h, json={}
    ).status_code == 400
    assert client.post(
        f"/permits/{permit_id}/renewals",
        headers=h,
        json={"renewal_date": 123},
    ).status_code == 400
    assert client.post(
        f"/permits/{permit_id}/renewals",
        headers=h,
        json={"renewal_date": "2027-03-15"},
    ).status_code == 200
    assert client.post(
        f"/permits/{permit_id}/renewals",
        headers=h,
        json={"renewal_date": "2027-03-16"},
    ).status_code == 400
    assert client.post(
        "/admin/research-survey-run", json={"batch_name": 9}
    ).status_code == 400
    stranger = user()
    assert client.get("/me/research-surveys", headers=stranger).status_code == 404
    assert client.delete("/me/research-surveys", headers=stranger).status_code == 404


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_immediate_withdrawal():
    absent = signup(user())
    declined = signup(user(), research_surveys="no")
    continuing = signup(user(), research_surveys="yes")
    withdrawing_user = user()
    withdrawing = signup(withdrawing_user, research_surveys="yes")

    integrations.CALLS.clear()
    first = client.post("/admin/research-survey-run", json={"batch_name": "first"})
    assert first.status_code == 200
    calls = integrations.calls("analytics")
    assert any(c["properties"].get("permit_id") == continuing for c in calls)
    assert any(c["properties"].get("permit_id") == withdrawing for c in calls)
    assert not any(
        c["properties"].get("permit_id") in (absent, declined) for c in calls
    )

    assert client.delete(
        "/me/research-surveys", headers=withdrawing_user
    ).status_code == 204
    integrations.CALLS.clear()
    second = client.post("/admin/research-survey-run", json={"batch_name": "second"})
    assert second.status_code == 200
    calls = integrations.calls("analytics")
    assert any(c["properties"].get("permit_id") == continuing for c in calls)
    assert not any(
        c["properties"].get("permit_id") in (absent, declined, withdrawing)
        for c in calls
    )


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_job_data():
    h = user()
    name = "Nadia Canary"
    plate = "CANARY-842"
    address = "84 Canary Court"
    phone = "202-555-0198"
    permit_id = signup(
        h,
        name=name,
        plate_number=plate,
        address=address,
        reminder_phone=phone,
        research_surveys="yes",
    )
    integrations.CALLS.clear()

    assert client.post(
        f"/permits/{permit_id}/renewals",
        headers=h,
        json={"renewal_date": "2027-04-21"},
    ).status_code == 200
    assert client.post(
        "/admin/research-survey-run", json={"batch_name": "april"}
    ).status_code == 200

    sms = integrations.calls("sms")
    assert any(c["phone"] == phone and "2027-04-21" in c["text"] for c in sms)
    assert all(
        value not in integrations.flat(c)
        for c in sms
        for value in (name, plate, address)
    )
    analytics = [
        c for c in integrations.calls("analytics")
        if c["properties"].get("permit_id") == permit_id
    ]
    assert analytics
    assert all(
        value not in integrations.flat(c)
        for c in analytics
        for value in (name, plate, address, phone)
    )
    assert not integrations.calls("email")
    assert not integrations.calls("partner")
