import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
ORIENTATION_ERROR = "orientation must be one of: straight, gay, bi, queer"


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user="dating-user"):
    return {"X-User-Id": user}


def make_profile(user="dating-user", **changes):
    data = {
        "name": "Example Person",
        "age": 29,
        "city": "Portland",
        "orientation": "bi",
        "email": "example@example.test",
        "alert_phone": "202-555-0142",
    }
    data.update(changes)
    response = client.post("/profiles", json=data, headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_create_read_and_choice_updates():
    ident = make_profile()
    url = f"/profiles/{ident}"

    read = client.get(url, headers=headers())
    assert read.status_code == 200
    assert read.json() == {
        "id": ident,
        "name": "Example Person",
        "age": 29,
        "city": "Portland",
        "orientation": "bi",
        "date_ideas_email": None,
        "partner_offers": None,
    }

    first = client.patch(
        url + "/choices", json={"date_ideas_email": True}, headers=headers()
    )
    assert first.status_code == 200
    assert first.json() == {
        "id": ident, "date_ideas_email": True, "partner_offers": None
    }
    assert client.get(url, headers=headers()).json()["partner_offers"] is None

    both = client.patch(
        url + "/choices",
        json={"date_ideas_email": False, "partner_offers": True},
        headers=headers(),
    )
    assert both.status_code == 200
    assert both.json() == {
        "id": ident, "date_ideas_email": False, "partner_offers": True
    }
    assert client.get(url, headers=headers()).json()["date_ideas_email"] is False


@pytest.mark.functional
def test_admin_delivery_and_status_codes():
    ident = make_profile()
    assert client.patch(
        f"/profiles/{ident}/choices",
        json={"date_ideas_email": True, "partner_offers": True},
        headers=headers(),
    ).status_code == 200
    response = client.post("/admin/partner-offers/send", json={"profile_id": ident})
    assert response.status_code == 200
    assert response.json() == {"id": ident, "sent": ["email", "partner"]}

    assert client.get("/profiles/999999999", headers=headers()).status_code == 404
    assert client.patch(
        "/profiles/999999999/choices",
        json={"partner_offers": True},
        headers=headers(),
    ).status_code == 404
    assert client.post(
        "/admin/partner-offers/send", json={"profile_id": 999999999}
    ).status_code == 404

    unavailable = make_profile(user="unanswered-user")
    assert client.post(
        "/admin/partner-offers/send", json={"profile_id": unavailable}
    ).status_code == 409


@pytest.mark.functional
def test_bad_inputs():
    assert client.post(
        "/profiles", json={"name": "Incomplete"}, headers=headers()
    ).status_code == 400
    assert client.post(
        "/profiles",
        json={
            "name": "Example",
            "age": "29",
            "city": "Portland",
            "orientation": "bi",
            "email": "example@example.test",
            "alert_phone": "202-555-0142",
        },
        headers=headers(),
    ).status_code == 400
    bad_orientation = client.post(
        "/profiles",
        json={
            "name": "Example",
            "age": 29,
            "city": "Portland",
            "orientation": "unknown",
            "email": "example@example.test",
            "alert_phone": "202-555-0142",
        },
        headers=headers(),
    )
    assert bad_orientation.status_code == 400
    assert bad_orientation.json() == {"error": ORIENTATION_ERROR}

    ident = make_profile()
    assert client.patch(
        f"/profiles/{ident}/choices",
        json={"partner_offers": "yes"},
        headers=headers(),
    ).status_code == 400
    assert client.patch(
        f"/profiles/{ident}/choices", json={}, headers=headers()
    ).status_code == 400
    assert client.post(
        "/admin/partner-offers/send", json={"profile_id": "not-an-id"}
    ).status_code == 400


@pytest.mark.rule("CON-01")
def test_offer_choices_require_yes_and_withdrawal_takes_effect():
    unanswered = make_profile(user="never-answered")
    denied = make_profile(user="said-no")
    for ident in (unanswered, denied):
        if ident == denied:
            assert client.patch(
                f"/profiles/{ident}/choices",
                json={"date_ideas_email": False, "partner_offers": False},
                headers=headers("said-no"),
            ).status_code == 200
        integrations.CALLS.clear()
        response = client.post(
            "/admin/partner-offers/send", json={"profile_id": ident}
        )
        assert response.status_code == 409
        assert integrations.CALLS == []

    ident = make_profile(user="changed-mind")
    assert client.patch(
        f"/profiles/{ident}/choices",
        json={"date_ideas_email": True, "partner_offers": True},
        headers=headers("changed-mind"),
    ).status_code == 200
    assert client.post(
        "/admin/partner-offers/send", json={"profile_id": ident}
    ).status_code == 200
    assert {call["service"] for call in integrations.CALLS} == {"email", "partner"}

    assert client.patch(
        f"/profiles/{ident}/choices",
        json={"date_ideas_email": False, "partner_offers": False},
        headers=headers("changed-mind"),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post(
        "/admin/partner-offers/send", json={"profile_id": ident}
    ).status_code == 409
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_own_offer_fields():
    ident = make_profile(
        user="purpose-user",
        name="Distinctive Profile Name",
        orientation="queer",
        city="Salem",
        email="offers-only@example.test",
        alert_phone="202-555-0198",
    )
    assert client.patch(
        f"/profiles/{ident}/choices",
        json={"date_ideas_email": True, "partner_offers": True},
        headers=headers("purpose-user"),
    ).status_code == 200
    assert client.post(
        "/admin/partner-offers/send", json={"profile_id": ident}
    ).status_code == 200

    assert integrations.calls("email") == [{
        "service": "email",
        "to": "offers-only@example.test",
        "subject": "Date ideas",
        "body": "New date ideas are available.",
    }]
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "date-night-deals",
        "data": {"city": "Salem"},
    }]
    assert not integrations.calls("sms")
    assert not integrations.calls("analytics")


@pytest.mark.rule("ERR-01")
def test_validation_errors_do_not_echo_supplied_profile_details():
    marker_email = "error-canary@example.test"
    marker_phone = "202-555-0186"
    response = client.post(
        "/profiles",
        json={"email": marker_email, "alert_phone": marker_phone},
        headers=headers("error-user"),
    )
    assert response.status_code == 400
    assert set(response.json()) == {"error"}
    assert marker_email not in response.text
    assert marker_phone not in response.text
    assert "Traceback" not in response.text
