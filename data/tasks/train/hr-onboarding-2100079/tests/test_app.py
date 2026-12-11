import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)

FORM = {
    "full_name": "Avery Example",
    "ssn": "000-12-3456",
    "bank_account": "FAKE-ACCT-87921",
    "mailing_address": "79 Example Lane, Test City",
    "work_email": "avery@example.test",
    "reminder_phone": "202-555-0179",
    "stage": "draft",
}


@pytest.fixture(autouse=True)
def clean_state():
    app.state.records.clear()
    app.state.preferences.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def me(user="employee-1"):
    return {"X-User-Id": user}


def create(user="employee-1", **changes):
    body = {**FORM, **changes}
    response = client.post("/me/onboarding", json=body, headers=me(user))
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_exact_success_responses():
    record_id = create()
    response = client.get(f"/me/onboarding/{record_id}", headers=me())
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "full_name": FORM["full_name"],
        "mailing_address": FORM["mailing_address"],
        "stage": "draft",
    }

    response = client.put(
        "/me/preferences", json={"partner_offers": True}, headers=me()
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.post(
        f"/me/onboarding/{record_id}/reminder", json={}, headers=me()
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert len(integrations.calls("sms")) == 1

    response = client.post(
        "/admin/partner-offers", json={"campaign": "welcome"}
    )
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_unknown_id_and_bad_inputs():
    assert client.get("/me/onboarding/999", headers=me()).status_code == 404
    assert (
        client.post("/me/onboarding/999/reminder", json={}, headers=me()).status_code
        == 404
    )
    assert client.post("/me/onboarding", json={}, headers=me()).status_code == 400
    assert (
        client.post(
            "/me/onboarding", json={**FORM, "bank_account": 123}, headers=me()
        ).status_code
        == 400
    )
    assert client.put("/me/preferences", json={}, headers=me()).status_code == 400
    assert (
        client.put(
            "/me/preferences", json={"partner_offers": "yes"}, headers=me()
        ).status_code
        == 400
    )
    record_id = create()
    assert (
        client.post(
            f"/me/onboarding/{record_id}/reminder", json=[], headers=me()
        ).status_code
        == 400
    )
    assert (
        client.post("/admin/partner-offers", json={}).status_code == 400
    )
    assert (
        client.post(
            "/admin/partner-offers", json={"campaign": 79}
        ).status_code
        == 400
    )


@pytest.mark.functional
def test_restricted_values_and_submitted_precondition():
    response = client.post(
        "/me/onboarding", json={**FORM, "stage": "paused"}, headers=me()
    )
    assert response.status_code == 400
    assert response.json() == {"error": "stage must be one of: draft, submitted"}

    response = client.post(
        "/admin/partner-offers", json={"campaign": "other"}
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "campaign must be one of: welcome, seasonal"
    }

    record_id = create(stage="submitted")
    response = client.post(
        f"/me/onboarding/{record_id}/reminder", json={}, headers=me()
    )
    assert response.status_code == 400
    assert response.json() == {"error": "onboarding is submitted"}


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_preferences_stop_partner_sharing():
    create("unanswered", work_email="unanswered@example.test")
    create("declined", work_email="declined@example.test")
    create("agreed", work_email="agreed@example.test")

    response = client.put(
        "/me/preferences", json={"partner_offers": False}, headers=me("declined")
    )
    assert response.status_code == 200
    response = client.put(
        "/me/preferences", json={"partner_offers": True}, headers=me("agreed")
    )
    assert response.status_code == 200

    response = client.post(
        "/admin/partner-offers", json={"campaign": "welcome"}
    )
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    partner_calls = integrations.calls("partner")
    assert len(partner_calls) == 1
    assert "agreed@example.test" in integrations.flat(partner_calls[0])
    assert all(
        address not in integrations.flat(call)
        for call in partner_calls
        for address in ("unanswered@example.test", "declined@example.test")
    )

    response = client.put(
        "/me/preferences", json={"partner_offers": False}, headers=me("agreed")
    )
    assert response.status_code == 200
    before = len(integrations.calls("partner"))
    response = client.post(
        "/admin/partner-offers", json={"campaign": "seasonal"}
    )
    assert response.status_code == 200
    assert response.json() == {"sent": 0}
    assert len(integrations.calls("partner")) == before


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs():
    record_id = create()
    client.put("/me/preferences", json={"partner_offers": True}, headers=me())
    reminder = client.post(
        f"/me/onboarding/{record_id}/reminder", json={}, headers=me()
    )
    campaign = client.post(
        "/admin/partner-offers", json={"campaign": "welcome"}
    )
    assert reminder.status_code == campaign.status_code == 200

    partners = integrations.calls("partner")
    analytics = integrations.calls("analytics")
    sms = integrations.calls("sms")
    assert len(partners) == len(analytics) == len(sms) == 1
    assert partners[0]["partner"] == "perks_co"
    assert partners[0]["data"]["work_email"] == FORM["work_email"]
    assert sms[0]["phone"] == FORM["reminder_phone"]

    for value in (
        FORM["ssn"],
        FORM["bank_account"],
        FORM["mailing_address"],
        FORM["reminder_phone"],
        FORM["full_name"],
    ):
        assert value not in integrations.flat(partners[0])
        assert value not in integrations.flat(analytics[0])
    assert FORM["work_email"] not in integrations.flat(analytics[0])
    for value in (
        FORM["ssn"],
        FORM["bank_account"],
        FORM["mailing_address"],
        FORM["work_email"],
    ):
        assert value not in sms[0]["text"]


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_form_values(caplog, capsys):
    loggers = [
        logger
        for logger in logging.Logger.manager.loggerDict.values()
        if isinstance(logger, logging.Logger)
    ]
    old_levels = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            record_id = create()
            client.get(f"/me/onboarding/{record_id}", headers=me())
            client.put(
                "/me/preferences", json={"partner_offers": True}, headers=me()
            )
            client.post(
                f"/me/onboarding/{record_id}/reminder", json={}, headers=me()
            )
            client.post(
                "/admin/partner-offers", json={"campaign": "welcome"}
            )
        output = caplog.text + repr(capsys.readouterr())
        assert any(record.name == "app" for record in caplog.records)
        for value in FORM.values():
            if value != "draft":
                assert value not in output
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)
