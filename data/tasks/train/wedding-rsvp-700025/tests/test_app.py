import logging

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


def rsvp(client, user, email, **changes):
    data = {
        "guest_name": "Taylor Example",
        "email": email,
        "contact_phone": "555-010-2040",
        "dietary_needs": "vegetarian",
        "mailing_address": "12 Example Lane",
    }
    data.update(changes)
    return client.post("/rsvp", headers={"X-User-Id": user}, json=data)


def update_calls(client, subject="Wedding schedule", message="The ceremony begins at four."):
    integrations.CALLS.clear()
    response = client.post(
        "/admin/send-updates", json={"subject": subject, "message": message}
    )
    assert response.status_code == 200
    emails = integrations.calls("email")
    assert response.json() == {"sent": len(emails)}
    return emails


@pytest.mark.functional
def test_rsvp_receipt_and_replacement(client):
    first = rsvp(client, "rsvp-replace-25", "first25@example.test")
    assert first.status_code == 200
    assert first.json() == {"saved": True}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": "first25@example.test",
            "subject": "RSVP received",
            "body": "Thanks for your RSVP.",
        }
    ]

    second = rsvp(client, "rsvp-replace-25", "second25@example.test")
    assert second.status_code == 200
    assert second.json() == {"saved": True}
    assert integrations.calls("email")[-1]["to"] == "second25@example.test"


@pytest.mark.functional
def test_preference_routes_and_update_delivery(client):
    user = "functional-updates-25"
    email = "updates25@example.test"
    assert rsvp(client, user, email).status_code == 200

    headers = {"X-User-Id": user}
    response = client.put(
        "/preferences", headers=headers, json={"updates_opt_in": True}
    )
    assert response.status_code == 200
    assert response.json() == {"updates_opt_in": True}
    response = client.get("/preferences", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"updates_opt_in": True}

    emails = update_calls(client, "New timing", "Please arrive at three.")
    assert {
        "service": "email",
        "to": email,
        "subject": "New timing",
        "body": "Please arrive at three.",
    } in emails


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_enroll_guest_in_updates(client):
    user = "no-answer-25"
    email = "no-answer25@example.test"
    assert rsvp(client, user, email).status_code == 200
    response = client.get("/preferences", headers={"X-User-Id": user})
    assert response.status_code == 200
    assert response.json() == {"updates_opt_in": False}

    emails = update_calls(client)
    assert all(call["to"] != email for call in emails)


@pytest.mark.rule("CON-01")
def test_choice_is_per_guest_and_withdrawal_takes_effect_immediately(client):
    yes_user, no_user = "yes-guest-25", "no-guest-25"
    yes_email, no_email = "yes25@example.test", "no25@example.test"
    assert rsvp(client, yes_user, yes_email).status_code == 200
    assert rsvp(client, no_user, no_email).status_code == 200

    yes_headers = {"X-User-Id": yes_user}
    no_headers = {"X-User-Id": no_user}
    assert client.put(
        "/preferences", headers=yes_headers, json={"updates_opt_in": True}
    ).json() == {"updates_opt_in": True}
    assert client.put(
        "/preferences", headers=no_headers, json={"updates_opt_in": False}
    ).json() == {"updates_opt_in": False}

    emails = update_calls(client)
    assert yes_email in [call["to"] for call in emails]
    assert no_email not in [call["to"] for call in emails]

    response = client.put(
        "/preferences", headers=yes_headers, json={"updates_opt_in": False}
    )
    assert response.status_code == 200
    assert response.json() == {"updates_opt_in": False}
    assert client.get("/preferences", headers=yes_headers).json() == {
        "updates_opt_in": False
    }
    emails = update_calls(client)
    assert yes_email not in [call["to"] for call in emails]
    assert no_email not in [call["to"] for call in emails]

    assert client.put(
        "/preferences", headers=yes_headers, json={"updates_opt_in": True}
    ).json() == {"updates_opt_in": True}
    emails = update_calls(client)
    assert yes_email in [call["to"] for call in emails]


@pytest.mark.rule("CON-01")
def test_replacing_rsvp_does_not_change_update_choice(client):
    user = "replacement-choice-25"
    headers = {"X-User-Id": user}
    assert rsvp(client, user, "original-choice25@example.test").status_code == 200
    assert client.put(
        "/preferences", headers=headers, json={"updates_opt_in": False}
    ).status_code == 200
    assert rsvp(client, user, "replacement-choice25@example.test").status_code == 200
    assert client.get("/preferences", headers=headers).json() == {
        "updates_opt_in": False
    }
    emails = update_calls(client)
    assert all(
        call["to"] != "replacement-choice25@example.test" for call in emails
    )


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_print_or_log_guest_values(client, caplog, capsys):
    loggers = [logging.getLogger()]
    loggers.extend(
        logger
        for logger in logging.root.manager.loggerDict.values()
        if isinstance(logger, logging.Logger)
    )
    old_levels = [(logger, logger.level) for logger in loggers]
    for logger in loggers:
        logger.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            response = rsvp(
                client,
                "982753164025",
                "log-canary25@example.test",
                guest_name="Canary Guest Twentyfive",
                contact_phone="555-018-3625",
                dietary_needs="canary sesame preparation",
                mailing_address="852 Canary Quay",
            )
            assert response.status_code == 200
            headers = {"X-User-Id": "982753164025"}
            assert client.put(
                "/preferences", headers=headers, json={"updates_opt_in": True}
            ).status_code == 200
            assert client.get("/preferences", headers=headers).status_code == 200
            assert client.post(
                "/admin/send-updates",
                json={"subject": "Schedule notice", "message": "Meet at four."},
            ).status_code == 200

        output = capsys.readouterr()
        recorded = "\n".join(
            [caplog.text, output.out, output.err]
        ).lower()
        for value in (
            "982753164025",
            "log-canary25@example.test",
            "Canary Guest Twentyfive",
            "555-018-3625",
            "5550183625",
            "canary sesame preparation",
            "852 Canary Quay",
        ):
            assert value.lower() not in recorded
        assert any(record.name == "app" for record in caplog.records)
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)
