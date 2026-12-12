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
    return {"X-User-Id": "caller-" + uuid.uuid4().hex}


def signup(headers, **changes):
    body = {
        "holder_name": "Test Holder",
        "email": "holder@example.test",
        "service_phone": "202-555-0148",
        "street_address": "17 Sample Lane",
        "city": "Testville",
        "meter_number": "MTR-TEST-4812",
        "meter_type": "electric",
        "usage_kwh": 184,
    }
    body.update(changes)
    return client.post("/signup", json=body, headers=headers)


@pytest.mark.functional
def test_routes_and_codes():
    h = user()
    made = signup(h, share_partner=True)
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    assert isinstance(made.json()["id"], int)

    changed = client.patch("/me", json={"share_partner": False}, headers=h)
    assert changed.status_code == 200
    assert changed.json() == {"share_partner": False}

    confirmed = client.post("/me/confirm", json={"reading_kwh": 195}, headers=h)
    assert confirmed.status_code == 200
    assert confirmed.json() == {"status": "confirmed"}
    assert any(c["service"] == "email" and c["to"] == "holder@example.test"
               for c in integrations.CALLS)

    run = client.post("/admin/offers-run", json={"cycle": "2026-12"})
    assert run.status_code == 200
    assert set(run.json()) == {"recorded", "shared"}
    assert all(isinstance(v, int) for v in run.json().values())


@pytest.mark.functional
def test_unknown_invalid_and_precondition():
    missing = user()
    assert client.patch("/me", json={"share_partner": False}, headers=missing).status_code == 404
    assert client.post("/me/confirm", json={"reading_kwh": 1}, headers=missing).status_code == 404

    h = user()
    assert signup(h, meter_type="steam").status_code == 400
    assert signup(h, meter_type="steam").json() == {
        "error": "meter_type must be one of: water, electric"
    }
    assert signup(h, usage_kwh="many").status_code == 400
    incomplete = {"holder_name": "Test Holder"}
    assert client.post("/signup", json=incomplete, headers=h).status_code == 400
    assert signup(h).status_code == 201
    assert client.patch("/me", json={"share_partner": "no"}, headers=h).status_code == 400
    assert client.patch("/me", json={}, headers=h).status_code == 400
    assert client.post("/me/confirm", json={"reading_kwh": "many"}, headers=h).status_code == 400
    assert client.post("/admin/offers-run", json={"cycle": 12}).status_code == 400
    assert client.post("/me/confirm", json={"reading_kwh": 200}, headers=h).status_code == 200
    assert client.post("/me/confirm", json={"reading_kwh": 201}, headers=h).status_code == 400


@pytest.mark.functional
def test_service_message_after_no_and_withdrawal():
    no, withdrawn = user(), user()
    assert signup(no, email="no@example.test", share_partner=False).status_code == 201
    assert signup(withdrawn, email="withdrawn@example.test", share_partner=True).status_code == 201
    assert client.patch("/me", json={"share_partner": False}, headers=withdrawn).status_code == 200
    for h in (no, withdrawn):
        assert client.post("/me/confirm", json={"reading_kwh": 220}, headers=h).status_code == 200
    recipients = {c["to"] for c in integrations.calls("email")}
    assert {"no@example.test", "withdrawn@example.test"} <= recipients


@pytest.mark.rule("CON-01")
def test_optional_run_requires_yes_and_obeys_immediate_withdrawal():
    absent, no, withdrawn, yes = (user() for _ in range(4))
    ids = {}
    for label, h, choice in (
        ("absent", absent, {}),
        ("no", no, {"share_partner": False}),
        ("withdrawn", withdrawn, {"share_partner": True}),
        ("yes", yes, {"share_partner": True}),
    ):
        response = signup(h, **choice)
        assert response.status_code == 201
        ids[label] = response.json()["id"]

    assert client.patch("/me", json={"share_partner": False}, headers=withdrawn).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers-run", json={"cycle": "consent-check"}).status_code == 200

    events = integrations.calls("analytics")
    assert any(c["properties"]["id"] == ids["yes"] for c in events)
    assert not any(c["properties"]["id"] in {ids["absent"], ids["no"], ids["withdrawn"]}
                   for c in events)
    partner_text = " ".join(integrations.flat(c) for c in integrations.calls("partner"))
    assert "Testville" in partner_text
    # Distinct names make the partner recipients independently observable.
    for forbidden in ("Absent-Offers", "No-Offers", "Withdrawn-Offers"):
        assert forbidden not in partner_text


@pytest.mark.rule("CON-01")
def test_partner_run_excludes_unanswered_and_withdrawn_names():
    cases = [
        ("Absent-Offers", {}),
        ("No-Offers", {"share_partner": False}),
        ("Withdrawn-Offers", {"share_partner": True}),
        ("Yes-Offers", {"share_partner": True}),
    ]
    headers = {}
    for name, choice in cases:
        h = user()
        headers[name] = h
        assert signup(h, holder_name=name, **choice).status_code == 201
    assert client.patch(
        "/me", json={"share_partner": False}, headers=headers["Withdrawn-Offers"]
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers-run", json={"cycle": "partner-check"}).status_code == 200
    text = " ".join(integrations.flat(c) for c in integrations.calls("partner"))
    assert "Yes-Offers" in text
    for name in ("Absent-Offers", "No-Offers", "Withdrawn-Offers"):
        assert name not in text


@pytest.mark.rule("PUR-01")
def test_outside_jobs_receive_their_respective_fields():
    h = user()
    response = signup(
        h,
        holder_name="Purpose Holder",
        email="purpose@example.test",
        service_phone="202-555-0199",
        street_address="93 Purpose Crescent",
        city="Purpose City",
        meter_number="MTR-PURPOSE-9922",
        usage_kwh=731,
        share_partner=True,
    )
    assert response.status_code == 201
    record_id = response.json()["id"]
    integrations.CALLS.clear()
    assert client.post("/admin/offers-run", json={"cycle": "purpose-check"}).status_code == 200

    analytics = [c for c in integrations.calls("analytics")
                 if c.get("properties", {}).get("id") == record_id]
    assert analytics
    for call in analytics:
        assert call["properties"]["usage_kwh"] == 731
        text = integrations.flat(call)
        for value in ("Purpose Holder", "purpose@example.test", "202-555-0199",
                      "93 Purpose Crescent", "Purpose City", "MTR-PURPOSE-9922"):
            assert value not in text

    partner = [c for c in integrations.calls("partner")
               if "Purpose Holder" in integrations.flat(c)]
    assert partner
    for call in partner:
        assert call["partner"] == "energy_savings"
        assert call["data"]["city"] == "Purpose City"
        text = integrations.flat(call)
        for value in ("purpose@example.test", "202-555-0199",
                      "93 Purpose Crescent", "MTR-PURPOSE-9922", "731"):
            assert value not in text
