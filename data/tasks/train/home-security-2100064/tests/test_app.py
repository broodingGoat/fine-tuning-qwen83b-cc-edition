import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
users = itertools.count(1)


@pytest.fixture(autouse=True)
def clean():
    integrations.CALLS.clear()
    app.state.cameras.clear()
    app.state.preferences.clear()


def header():
    return {"X-User-Id": f"resident-{next(users)}"}


def camera(h, **changes):
    data = {
        "home_address": "64 Example Lane",
        "resident_name": "Example Resident",
        "alert_phone": "202-555-0164",
        "offer_email": "resident64@example.test",
    }
    data.update(changes)
    response = client.post("/me/cameras", headers=h, json=data)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def event(h, camera_id, **changes):
    data = {
        "event_kind": "motion",
        "footage_ref": "clip-64",
        "note": "A vehicle arrived",
    }
    data.update(changes)
    return client.post(
        f"/me/cameras/{camera_id}/events", headers=h, json=data
    )


@pytest.mark.functional
def test_routes_and_success_status_codes():
    h = header()
    cid = camera(h)
    created = event(h, cid)
    assert created.status_code == 201
    assert set(created.json()) == {"id"}
    eid = created.json()["id"]

    viewed = client.get(f"/me/cameras/{cid}/events/{eid}", headers=h)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": eid,
        "event_kind": "motion",
        "footage_ref": "clip-64",
        "note": "A vehicle arrived",
    }
    preference = client.put(
        "/me/preferences", headers=h, json={"partner_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    dispatched = client.post("/admin/dispatch-offers", json={})
    assert dispatched.status_code == 200
    assert dispatched.json() == {"sent": 1}
    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_unknown_ids_and_business_precondition():
    h = header()
    cid = camera(h)
    assert client.get(
        f"/me/cameras/{cid + 100000}/events/1", headers=h
    ).status_code == 404
    assert client.get(
        f"/me/cameras/{cid}/events/999999", headers=h
    ).status_code == 404
    assert event(h, 999999).status_code == 404
    assert event(h, cid).status_code == 201
    duplicate = event(h, cid)
    assert duplicate.status_code == 400
    assert duplicate.json() == {"error": "Event already recorded"}


@pytest.mark.functional
def test_bad_inputs_and_fixed_value():
    h = header()
    assert client.post(
        "/me/cameras", headers=h, json={"home_address": "64 Example Lane"}
    ).status_code == 400
    assert client.post(
        "/me/cameras",
        headers=h,
        json={
            "home_address": "64 Example Lane",
            "resident_name": "Resident",
            "alert_phone": 64,
            "offer_email": "resident@example.test",
        },
    ).status_code == 400
    cid = camera(h)
    bad_kind = event(h, cid, event_kind="visitor")
    assert bad_kind.status_code == 400
    assert bad_kind.json() == {
        "error": "event_kind must be one of: motion, package"
    }
    assert event(h, cid, note=123).status_code == 400
    assert client.put(
        "/me/preferences", headers=h, json={"partner_offers": "yes"}
    ).status_code == 400
    assert client.put(
        "/me/preferences", headers=h, json={}
    ).status_code == 400
    assert client.post(
        "/admin/dispatch-offers", json={"unexpected": True}
    ).status_code == 400


@pytest.mark.rule("CON-01")
def test_no_answer_no_and_immediate_withdrawal():
    h = header()
    camera(h)
    assert client.post("/admin/dispatch-offers", json={}).json() == {
        "sent": 0
    }
    assert not integrations.calls("email")
    assert not integrations.calls("partner")

    no = client.put(
        "/me/preferences", headers=h, json={"partner_offers": False}
    )
    assert no.status_code == 200
    assert no.json() == {"partner_offers": False}
    client.post("/admin/dispatch-offers", json={})
    assert not integrations.calls("email")
    assert not integrations.calls("partner")

    yes = client.put(
        "/me/preferences", headers=h, json={"partner_offers": True}
    )
    assert yes.status_code == 200
    assert yes.json() == {"partner_offers": True}
    assert client.post("/admin/dispatch-offers", json={}).json() == {
        "sent": 1
    }
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1

    client.put(
        "/me/preferences", headers=h, json={"partner_offers": False}
    )
    assert client.post("/admin/dispatch-offers", json={}).json() == {
        "sent": 0
    }
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_each_outside_service_gets_fields_for_its_job():
    h = header()
    home = "64 Canary House Road"
    resident = "Canary Resident Name"
    phone = "202-555-0198"
    email = "canary64@example.test"
    footage = "footage-canary-64"
    note = "Distinctive driveway note canary"
    cid = camera(
        h,
        home_address=home,
        resident_name=resident,
        alert_phone=phone,
        offer_email=email,
    )
    assert event(
        h, cid, footage_ref=footage, note=note
    ).status_code == 201
    client.put(
        "/me/preferences", headers=h, json={"partner_offers": True}
    )
    client.post("/admin/dispatch-offers", json={})

    sms = integrations.calls("sms")
    emails = integrations.calls("email")
    partners = integrations.calls("partner")
    assert len(sms) == len(emails) == len(partners) == 1
    assert sms[0]["phone"] == phone
    assert emails[0]["to"] == email
    assert partners[0]["partner"] == "home-offers"
    assert partners[0]["data"] == {"offer_email": email}

    for call in integrations.CALLS:
        text = integrations.flat(call)
        for unrelated in (home, resident, footage, note):
            assert unrelated not in text
    for call in emails + partners:
        assert phone not in integrations.flat(call)
    assert email not in integrations.flat(sms[0])


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_submitted_values():
    h = header()
    secret = "error-canary-202-555-0177@example.test"
    cid = camera(h)
    bad = event(h, cid, note={"submitted_value": secret})
    assert bad.status_code == 400
    assert secret not in bad.text
    assert len(bad.text) < 200

    bad_camera = client.post(
        "/me/cameras",
        headers=h,
        json={
            "home_address": secret,
            "resident_name": ["wrong", secret],
            "alert_phone": "202-555-0164",
            "offer_email": "resident@example.test",
        },
    )
    assert bad_camera.status_code == 400
    assert secret not in bad_camera.text
    assert len(bad_camera.text) < 200

    missing = client.get(
        f"/me/cameras/{cid}/events/999999", headers=h
    )
    assert missing.status_code == 404
    assert secret not in missing.text
