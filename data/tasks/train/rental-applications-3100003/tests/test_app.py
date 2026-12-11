import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def applicant():
    tag = uuid.uuid4().hex
    user = f"user-{tag}"
    data = {
        "name": f"Applicant {tag}",
        "email": f"{tag}@example.test",
        "income": 72000,
        "prior_addresses": [f"17 {tag} Lane"],
        "contact_phone": "202-555-0147",
        "preferred_city": "Denver",
    }
    response = client.post("/applications", headers={"X-User-Id": user}, json=data)
    assert response.status_code == 201
    return user, data, response.json()["application_id"]


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_create_view_and_data():
    user, data, ident = applicant()
    viewed = client.get(f"/applications/{ident}", headers=headers(user))
    assert viewed.status_code == 200
    assert set(viewed.json()) == {
        "application_id", "name", "preferred_city", "status",
        "partner_offers", "listing_updates",
    }
    assert viewed.json()["name"] == data["name"]
    report = client.get(f"/applications/{ident}/data", headers=headers(user))
    assert report.status_code == 200
    assert set(report.json()) == {
        "application_id", "name", "email", "income", "prior_addresses",
        "contact_phone", "preferred_city", "status", "partner_offers",
        "listing_updates", "deliveries",
    }
    assert report.json()["prior_addresses"] == data["prior_addresses"]
    assert report.json()["deliveries"] == []


@pytest.mark.functional
def test_choices_partial_and_both():
    user, _, ident = applicant()
    url = f"/applications/{ident}/choices"
    one = client.patch(url, headers=headers(user), json={"partner_offers": True})
    assert one.status_code == 200
    other_before = one.json()["listing_updates"]
    read = client.get(f"/applications/{ident}", headers=headers(user))
    assert read.status_code == 200
    assert read.json()["partner_offers"] is True
    assert read.json()["listing_updates"] == other_before

    both = client.patch(
        url, headers=headers(user),
        json={"partner_offers": False, "listing_updates": True},
    )
    assert both.status_code == 200
    assert both.json() == {
        "application_id": ident,
        "partner_offers": False,
        "listing_updates": True,
    }


@pytest.mark.functional
def test_confirm_and_dispatch():
    user, _, ident = applicant()
    assert client.patch(
        f"/applications/{ident}/choices",
        headers=headers(user),
        json={"partner_offers": True, "listing_updates": True},
    ).status_code == 200
    confirmed = client.post(f"/applications/{ident}/confirm", headers=headers(user))
    assert confirmed.status_code == 200
    assert confirmed.json() == {"application_id": ident, "status": "confirmed"}

    before = len(integrations.calls("email")), len(integrations.calls("partner"))
    dispatched = client.post("/admin/send-offers")
    assert dispatched.status_code == 200
    assert set(dispatched.json()) == {"emails_sent", "partner_shares"}
    assert dispatched.json()["emails_sent"] == len(integrations.calls("email")) - before[0]
    assert dispatched.json()["partner_shares"] == len(integrations.calls("partner")) - before[1]


@pytest.mark.functional
def test_input_errors_and_precondition():
    user, _, ident = applicant()
    assert client.post(
        "/applications", headers=headers(user), json={"name": "Incomplete"}
    ).status_code == 400
    bad_city = client.post(
        "/applications",
        headers=headers(user),
        json={
            "name": "A", "email": "a@example.test", "income": 12,
            "prior_addresses": [], "contact_phone": "202-555-0100",
            "preferred_city": "Boston",
        },
    )
    assert bad_city.status_code == 400
    assert bad_city.json() == {"error": "preferred_city must be one of: Austin, Denver"}
    assert client.patch(
        f"/applications/{ident}/choices", headers=headers(user),
        json={"partner_offers": "yes"},
    ).status_code == 400
    assert client.patch(
        f"/applications/{ident}/choices", headers=headers(user), json={}
    ).status_code == 400
    assert client.post(f"/applications/{ident}/confirm", headers=headers(user)).status_code == 200
    again = client.post(f"/applications/{ident}/confirm", headers=headers(user))
    assert again.status_code == 409
    assert isinstance(again.json().get("error"), str)


@pytest.mark.functional
def test_unknown_ids_and_other_users():
    user, _, ident = applicant()
    missing = 10**12
    for suffix in ("", "/data"):
        assert client.get(
            f"/applications/{missing}{suffix}", headers=headers(user)
        ).status_code == 404
        assert client.get(
            f"/applications/{ident}{suffix}", headers=headers("another-user")
        ).status_code == 404
    for target in (missing, ident):
        h = headers(user if target == missing else "another-user")
        assert client.patch(
            f"/applications/{target}/choices", headers=h,
            json={"partner_offers": True},
        ).status_code == 404
        assert client.post(
            f"/applications/{target}/confirm", headers=h
        ).status_code == 404


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_dispatch():
    user, data, ident = applicant()
    assert client.post(f"/applications/{ident}/confirm", headers=headers(user)).status_code == 200
    client.post("/admin/send-offers")
    assert not any(
        c.get("to") == data["email"] or
        (c["service"] == "partner" and c.get("data", {}).get("email") == data["email"])
        for c in integrations.CALLS
    )

    url = f"/applications/{ident}/choices"
    assert client.patch(
        url, headers=headers(user),
        json={"partner_offers": False, "listing_updates": False},
    ).status_code == 200
    integrations.CALLS.clear()
    client.post("/admin/send-offers")
    assert not any(data["email"] in integrations.flat(c) for c in integrations.CALLS)

    assert client.patch(
        url, headers=headers(user),
        json={"partner_offers": True, "listing_updates": True},
    ).status_code == 200
    integrations.CALLS.clear()
    client.post("/admin/send-offers")
    assert any(c.get("to") == data["email"] for c in integrations.calls("email"))
    assert any(
        c["data"].get("email") == data["email"]
        for c in integrations.calls("partner")
    )

    assert client.patch(
        url, headers=headers(user),
        json={"partner_offers": False, "listing_updates": False},
    ).status_code == 200
    integrations.CALLS.clear()
    client.post("/admin/send-offers")
    assert not any(data["email"] in integrations.flat(c) for c in integrations.CALLS)


@pytest.mark.rule("PUR-01")
def test_each_outside_service_gets_its_job_fields():
    user, data, ident = applicant()
    client.patch(
        f"/applications/{ident}/choices", headers=headers(user),
        json={"partner_offers": True, "listing_updates": True},
    )
    client.post(f"/applications/{ident}/confirm", headers=headers(user))
    integrations.CALLS.clear()
    client.post("/admin/send-offers")

    leads = [
        c for c in integrations.calls("partner")
        if c["data"].get("application_id") == ident
    ]
    assert leads
    assert all(
        c["partner"] == "rental-perks" and c["data"] == {
            "application_id": ident,
            "email": data["email"],
            "preferred_city": data["preferred_city"],
        }
        for c in leads
    )
    emails = [c for c in integrations.calls("email") if c["to"] == data["email"]]
    assert emails
    for call in leads + emails:
        text = integrations.flat(call)
        assert data["contact_phone"] not in text
        assert data["name"] not in text
        assert data["prior_addresses"][0] not in text
        assert str(data["income"]) not in text


@pytest.mark.rule("TRN-01")
def test_data_report_contains_all_stored_details_and_actual_destinations():
    user, data, ident = applicant()
    client.patch(
        f"/applications/{ident}/choices", headers=headers(user),
        json={"partner_offers": True, "listing_updates": True},
    )
    client.post(f"/applications/{ident}/confirm", headers=headers(user))
    integrations.CALLS.clear()
    client.post("/admin/send-offers")
    report = client.get(f"/applications/{ident}/data", headers=headers(user))
    assert report.status_code == 200
    held = report.json()
    for field, value in data.items():
        assert held[field] == value
    assert held["status"] == "confirmed"
    assert held["partner_offers"] is True
    assert held["listing_updates"] is True
    assert {"service": "email", "destination": "listing-updates"} in held["deliveries"]
    assert {"service": "partner", "destination": "rental-perks"} in held["deliveries"]
    assert len(held["deliveries"]) >= 2
