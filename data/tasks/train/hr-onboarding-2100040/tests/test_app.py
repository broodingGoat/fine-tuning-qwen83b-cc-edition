import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def employee():
    tag = uuid.uuid4().hex[:12]
    header = {"X-User-Id": f"employee-{tag}"}
    fields = {
        "full_name": f"Example Employee {tag}",
        "national_id": f"999-88-{tag}",
        "payroll_account": f"FAKE-BANK-{tag}",
        "home_address": f"42 Example Lane {tag}",
        "office_city": f"Example City {tag}",
        "work_email": f"work-{tag}@example.test",
        "reminder_mobile": f"202-555-{tag}",
        "offer_email": f"offers-{tag}@example.test",
    }
    return header, fields


def create_employee():
    header, fields = employee()
    response = client.post("/me/onboarding", headers=header, json=fields)
    assert response.status_code == 201
    return header, fields, response.json()["onboarding_id"]


def campaign():
    response = client.post(
        "/admin/campaigns",
        json={"partner": "commuter", "offer_title": "Starter transit pass"},
    )
    assert response.status_code == 201
    return response.json()["campaign_id"]


def send(campaign_id):
    return client.post(f"/admin/campaigns/{campaign_id}/send")


@pytest.mark.functional
def test_every_route_and_status():
    header, fields, onboarding_id = create_employee()

    viewed = client.get("/me/onboarding", headers=header)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "onboarding_id": onboarding_id,
        **fields,
        "partner_offers": None,
    }

    preference = client.put(
        "/me/preferences", headers=header, json={"partner_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    roster = client.get("/admin/onboarding")
    assert roster.status_code == 200
    assert {
        "onboarding_id": onboarding_id,
        "full_name": fields["full_name"],
        "office_city": fields["office_city"],
    } in roster.json()["records"]

    campaign_id = campaign()
    result = send(campaign_id)
    assert result.status_code == 200
    assert result.json()["campaign_id"] == campaign_id
    assert result.json()["sent"] >= 1

    deleted = client.delete("/me/onboarding", headers=header)
    assert deleted.status_code == 204
    assert deleted.content == b""


@pytest.mark.functional
def test_errors_have_specified_statuses():
    missing_header, _ = employee()
    assert client.get("/me/onboarding", headers=missing_header).status_code == 404
    assert client.delete("/me/onboarding", headers=missing_header).status_code == 404
    assert (
        client.put(
            "/me/preferences",
            headers=missing_header,
            json={"partner_offers": True},
        ).status_code
        == 404
    )
    assert send(987654321).status_code == 404

    header, fields = employee()
    assert (
        client.post("/me/onboarding", headers=header, json={"full_name": "A"})
        .status_code
        == 400
    )
    wrong = dict(fields, payroll_account=123)
    assert client.post("/me/onboarding", headers=header, json=wrong).status_code == 400

    created = client.post("/me/onboarding", headers=header, json=fields)
    assert created.status_code == 201
    assert client.post("/me/onboarding", headers=header, json=fields).status_code == 400
    assert (
        client.put(
            "/me/preferences", headers=header, json={"partner_offers": "yes"}
        ).status_code
        == 400
    )
    assert client.put("/me/preferences", headers=header, json={}).status_code == 400

    assert client.post("/admin/campaigns", json={"partner": "lunch"}).status_code == 400
    assert (
        client.post(
            "/admin/campaigns", json={"partner": "lunch", "offer_title": 12}
        ).status_code
        == 400
    )
    invalid = client.post(
        "/admin/campaigns",
        json={"partner": "other", "offer_title": "An offer"},
    )
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "partner must be one of: commuter, lunch"}

    campaign_id = campaign()
    assert send(campaign_id).status_code == 200
    assert send(campaign_id).status_code == 400


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_send():
    unanswered_header, unanswered, _ = create_employee()
    no_header, no_fields, _ = create_employee()
    changing_header, changing, _ = create_employee()
    yes_header, yes_fields, _ = create_employee()

    for header in (no_header, yes_header, changing_header):
        assert (
            client.put(
                "/me/preferences", headers=header, json={"partner_offers": True}
            ).status_code
            == 200
        )
    assert (
        client.put(
            "/me/preferences", headers=no_header, json={"partner_offers": False}
        ).status_code
        == 200
    )

    first = campaign()
    assert send(first).status_code == 200
    first_calls = list(integrations.CALLS)
    assert any(
        call["service"] == "email" and call["to"] == changing["offer_email"]
        for call in first_calls
    )
    for fields in (unanswered, no_fields):
        assert all(
            fields["offer_email"] not in integrations.flat(call)
            for call in first_calls
            if call["service"] in ("email", "partner")
        )

    assert (
        client.put(
            "/me/preferences",
            headers=changing_header,
            json={"partner_offers": False},
        ).status_code
        == 200
    )
    integrations.CALLS.clear()
    second = campaign()
    assert send(second).status_code == 200
    assert any(
        call["service"] == "email" and call["to"] == yes_fields["offer_email"]
        for call in integrations.CALLS
    )
    for fields in (unanswered, no_fields, changing):
        assert all(
            fields["offer_email"] not in integrations.flat(call)
            for call in integrations.CALLS
            if call["service"] in ("email", "partner")
        )


@pytest.mark.rule("PUR-01")
def test_offer_integrations_receive_offer_details_not_onboarding_details():
    header, fields, _ = create_employee()
    assert (
        client.put(
            "/me/preferences", headers=header, json={"partner_offers": True}
        ).status_code
        == 200
    )
    integrations.CALLS.clear()
    campaign_id = campaign()
    assert send(campaign_id).status_code == 200

    emails = [
        call
        for call in integrations.calls("email")
        if call["to"] == fields["offer_email"]
    ]
    assert emails
    assert "Starter transit pass" in emails[0]["body"]
    partners = [
        call
        for call in integrations.calls("partner")
        if call["data"].get("offer_email") == fields["offer_email"]
    ]
    assert partners
    assert partners[0]["partner"] == "commuter"
    assert partners[0]["data"] == {
        "offer_email": fields["offer_email"],
        "office_city": fields["office_city"],
    }

    unrelated = (
        "full_name",
        "national_id",
        "payroll_account",
        "home_address",
        "work_email",
        "reminder_mobile",
    )
    for call in integrations.CALLS:
        if call["service"] in ("email", "partner"):
            flattened = integrations.flat(call)
            assert all(fields[key] not in flattened for key in unrelated)


@pytest.mark.rule("DEL-01")
def test_deleted_onboarding_disappears_from_roster_and_future_campaigns():
    header, fields, old_id = create_employee()
    assert (
        client.put(
            "/me/preferences", headers=header, json={"partner_offers": True}
        ).status_code
        == 200
    )
    deleted = client.delete("/me/onboarding", headers=header)
    assert deleted.status_code == 204
    assert client.get("/me/onboarding", headers=header).status_code == 404
    assert client.delete("/me/onboarding", headers=header).status_code == 404

    roster = client.get("/admin/onboarding")
    assert roster.status_code == 200
    assert all(row["onboarding_id"] != old_id for row in roster.json()["records"])
    assert all(
        fields["full_name"] not in str(row) for row in roster.json()["records"]
    )

    integrations.CALLS.clear()
    assert send(campaign()).status_code == 200
    assert all(
        fields["offer_email"] not in integrations.flat(call)
        for call in integrations.CALLS
    )

    replacement = dict(fields, full_name="Replacement Employee")
    recreated = client.post("/me/onboarding", headers=header, json=replacement)
    assert recreated.status_code == 201
    assert recreated.json()["onboarding_id"] != old_id
    assert client.get("/me/onboarding", headers=header).json()["partner_offers"] is None
