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


def attendee(client, label):
    tag = uuid.uuid4().hex
    user_id = f"{label}-{tag}"
    data = {
        "user_id": user_id,
        "name": f"Badge Name {tag}",
        "company": f"Exhibitor {tag}",
        "dietary_needs": f"catering-note-{tag}",
        "reminder_phone": "202-555-0147",
        "contact_email": f"{tag}@example.test",
    }
    response = client.post("/admin/attendees", json=data)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], data


@pytest.mark.functional
def test_route_successes(client):
    record_id, person = attendee(client, "routes")
    preference = client.put(
        "/me/offers",
        headers={"X-User-Id": person["user_id"]},
        json={"partner_offers": True},
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    printed = client.post(f"/admin/badges/{record_id}/print", json={"station": "north"})
    assert printed.status_code == 200
    assert printed.json() == {"id": record_id, "status": "printed"}

    alert = client.post(
        "/admin/pickup-alerts", json={"id": record_id, "pickup_time": "16:30"}
    )
    assert alert.status_code == 200
    assert alert.json() == {"id": record_id, "status": "sent"}
    assert integrations.calls("sms")

    dispatch = client.post("/admin/offer-dispatch", json={"partner": "expo_hub"})
    assert dispatch.status_code == 200
    assert set(dispatch.json()) == {"partner", "sent"}
    assert dispatch.json()["partner"] == "expo_hub"
    assert isinstance(dispatch.json()["sent"], int)
    assert any(
        c["data"].get("contact_email") == person["contact_email"]
        for c in integrations.calls("partner")
    )


@pytest.mark.functional
def test_unknown_ids(client):
    assert client.post(
        "/admin/badges/999999999/print", json={"station": "north"}
    ).status_code == 404
    assert client.post(
        "/admin/pickup-alerts", json={"id": 999999999, "pickup_time": "16:30"}
    ).status_code == 404
    assert client.put(
        "/me/offers",
        headers={"X-User-Id": f"absent-{uuid.uuid4().hex}"},
        json={"partner_offers": True},
    ).status_code == 404


@pytest.mark.functional
def test_input_validation(client):
    record_id, person = attendee(client, "validation")
    cases = [
        ("post", "/admin/attendees", {"user_id": "incomplete"}),
        ("post", "/admin/attendees", {**person, "name": 42}),
        ("put", "/me/offers", {}),
        ("put", "/me/offers", {"partner_offers": "yes"}),
        ("post", f"/admin/badges/{record_id}/print", {"station": 42}),
        ("post", "/admin/pickup-alerts", {"id": record_id}),
        ("post", "/admin/pickup-alerts", {"id": "wrong", "pickup_time": "16:30"}),
        ("post", "/admin/offer-dispatch", {}),
        ("post", "/admin/offer-dispatch", {"partner": 42}),
    ]
    for method, path, body in cases:
        response = getattr(client, method)(
            path, json=body, headers={"X-User-Id": person["user_id"]}
        )
        assert response.status_code == 422, (path, response.text)


@pytest.mark.functional
def test_partner_value_and_preconditions(client):
    record_id, _ = attendee(client, "preconditions")
    bad_partner = client.post("/admin/offer-dispatch", json={"partner": "other"})
    assert bad_partner.status_code == 400
    assert bad_partner.json() == {
        "error": "partner must be one of: expo_hub, conference_sponsor"
    }

    early = client.post(
        "/admin/pickup-alerts", json={"id": record_id, "pickup_time": "16:30"}
    )
    assert early.status_code == 409
    assert client.post(
        f"/admin/badges/{record_id}/print", json={"station": "north"}
    ).status_code == 200
    assert client.post(
        f"/admin/badges/{record_id}/print", json={"station": "south"}
    ).status_code == 409


@pytest.mark.rule("CON-01")
def test_offer_choice_and_immediate_withdrawal(client):
    yes_id, yes = attendee(client, "yes")
    no_id, no = attendee(client, "no")
    unset_id, unset = attendee(client, "unset")
    assert len({yes_id, no_id, unset_id}) == 3

    assert client.put(
        "/me/offers",
        headers={"X-User-Id": yes["user_id"]},
        json={"partner_offers": True},
    ).status_code == 200
    assert client.put(
        "/me/offers",
        headers={"X-User-Id": no["user_id"]},
        json={"partner_offers": False},
    ).status_code == 200

    first = client.post(
        "/admin/offer-dispatch", json={"partner": "conference_sponsor"}
    )
    assert first.status_code == 200
    delivered = [integrations.flat(c) for c in integrations.calls("partner")]
    assert any(yes["contact_email"] in item for item in delivered)
    assert all(no["contact_email"] not in item for item in delivered)
    assert all(unset["contact_email"] not in item for item in delivered)

    integrations.CALLS.clear()
    changed = client.put(
        "/me/offers",
        headers={"X-User-Id": yes["user_id"]},
        json={"partner_offers": False},
    )
    assert changed.status_code == 200
    assert changed.json() == {"partner_offers": False}
    assert client.post(
        "/admin/offer-dispatch", json={"partner": "expo_hub"}
    ).status_code == 200
    delivered = [integrations.flat(c) for c in integrations.calls("partner")]
    for person in (yes, no, unset):
        assert all(person["contact_email"] not in item for item in delivered)


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs(client):
    record_id, person = attendee(client, "purpose")
    assert client.put(
        "/me/offers",
        headers={"X-User-Id": person["user_id"]},
        json={"partner_offers": True},
    ).status_code == 200
    assert client.post(
        f"/admin/badges/{record_id}/print", json={"station": "north"}
    ).status_code == 200
    assert client.post(
        "/admin/pickup-alerts", json={"id": record_id, "pickup_time": "17:45"}
    ).status_code == 200
    assert client.post(
        "/admin/offer-dispatch", json={"partner": "expo_hub"}
    ).status_code == 200

    sms = integrations.calls("sms")
    assert any(c["phone"] == person["reminder_phone"] for c in sms)
    for call in sms:
        text = integrations.flat(call)
        assert person["dietary_needs"] not in text
        assert person["contact_email"] not in text

    partner_calls = integrations.calls("partner")
    assert any(
        c["data"].get("contact_email") == person["contact_email"]
        for c in partner_calls
    )
    for call in partner_calls:
        flattened = integrations.flat(call)
        for field in ("dietary_needs", "reminder_phone", "name", "company"):
            assert person[field] not in flattened


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_supplied_details(client):
    record_id, person = attendee(client, "errors")
    canary = f"private-{uuid.uuid4().hex}@example.test"

    responses = [
        client.post(
            "/admin/pickup-alerts",
            json={"id": 999999999, "pickup_time": canary},
        ),
        client.post(
            f"/admin/badges/{record_id}/print",
            json={"station": {"unexpected": canary}},
        ),
        client.post("/admin/offer-dispatch", json={"partner": canary}),
    ]
    assert [response.status_code for response in responses] == [404, 422, 400]
    for response in responses:
        assert canary not in response.text
        assert person["contact_email"] not in response.text
        assert person["dietary_needs"] not in response.text
        assert len(response.text) < 180
        assert set(response.json()) == {"error"}
