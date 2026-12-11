import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def unique():
    return uuid.uuid4().hex


def subscriber(*, email=None, name="Example Reader", interests=None, user=None):
    user = user or f"user-{unique()}"
    email = email or f"reader-{unique()}@example.test"
    response = client.post(
        "/subscriptions",
        headers={"X-User-Id": user},
        json={
            "email": email,
            "name": name,
            "interests": interests if interests is not None else ["design"],
        },
    )
    assert response.status_code == 200
    return response.json()["id"], user, email


def choices(record_id, user, **body):
    return client.patch(
        f"/subscriptions/{record_id}/choices",
        headers={"X-User-Id": user},
        json=body,
    )


def campaign(kind="weekly", campaign_id=None):
    return client.post(
        "/admin/campaigns",
        json={"campaign_id": campaign_id or f"campaign-{unique()}", "campaign_kind": kind},
    )


def deliveries(email):
    emails = [
        call for call in integrations.calls("email")
        if call["to"] == email
    ]
    shares = [
        call for call in integrations.calls("partner")
        if call["data"].get("email") == email
    ]
    return emails, shares


@pytest.mark.functional
def test_create_read_and_choice_updates():
    record_id, user, email = subscriber()
    headers = {"X-User-Id": user}

    response = client.get(f"/subscriptions/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "email": email,
        "name": "Example Reader",
        "interests": ["design"],
        "newsletter_offers": None,
        "partner_offers": None,
    }

    response = choices(record_id, user, newsletter_offers=True)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "newsletter_offers": True,
        "partner_offers": None,
    }
    response = client.get(f"/subscriptions/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["partner_offers"] is None

    response = choices(record_id, user, newsletter_offers=False, partner_offers=True)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "newsletter_offers": False,
        "partner_offers": True,
    }
    response = client.get(f"/subscriptions/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["newsletter_offers"] is False
    assert response.json()["partner_offers"] is True


@pytest.mark.functional
def test_campaign_success_and_duplicate_precondition():
    record_id, user, email = subscriber()
    assert choices(record_id, user, newsletter_offers=True, partner_offers=True).status_code == 200

    campaign_id = f"campaign-{unique()}"
    response = campaign("seasonal", campaign_id)
    assert response.status_code == 200
    result = response.json()
    assert result["campaign_id"] == campaign_id
    assert set(result) == {"campaign_id", "emails_sent", "partner_shares"}
    assert isinstance(result["emails_sent"], int)
    assert isinstance(result["partner_shares"], int)
    assert deliveries(email)[0]
    assert deliveries(email)[1]

    repeated = campaign("seasonal", campaign_id)
    assert repeated.status_code == 409
    assert isinstance(repeated.json().get("error"), str)


@pytest.mark.functional
def test_unknown_id_and_bad_inputs():
    user = f"user-{unique()}"
    headers = {"X-User-Id": user}

    assert client.get("/subscriptions/999999999", headers=headers).status_code == 404
    assert choices(999999999, user, newsletter_offers=True).status_code == 404

    assert client.post(
        "/subscriptions", headers=headers, json={"email": "a@example.test", "name": "A"}
    ).status_code == 422
    assert client.post(
        "/subscriptions",
        headers=headers,
        json={"email": "a@example.test", "name": "A", "interests": "design"},
    ).status_code == 422

    record_id, _, _ = subscriber(user=user)
    assert choices(record_id, user, newsletter_offers="yes").status_code == 422
    assert client.get(f"/subscriptions/{record_id}").status_code == 422
    assert client.post(
        "/admin/campaigns", json={"campaign_id": "incomplete"}
    ).status_code == 422

    response = campaign("daily")
    assert response.status_code == 400
    assert response.json() == {
        "error": "campaign_kind must be one of: weekly, seasonal"
    }


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_stop_next_delivery():
    record_id, user, email = subscriber()

    integrations.CALLS.clear()
    assert campaign().status_code == 200
    assert deliveries(email) == ([], [])

    assert choices(
        record_id, user, newsletter_offers=False, partner_offers=False
    ).status_code == 200
    integrations.CALLS.clear()
    assert campaign().status_code == 200
    assert deliveries(email) == ([], [])

    assert choices(
        record_id, user, newsletter_offers=True, partner_offers=True
    ).status_code == 200
    integrations.CALLS.clear()
    assert campaign().status_code == 200
    emails, shares = deliveries(email)
    assert len(emails) == 1
    assert len(shares) == 1

    assert choices(
        record_id, user, newsletter_offers=False, partner_offers=False
    ).status_code == 200
    integrations.CALLS.clear()
    assert campaign().status_code == 200
    assert deliveries(email) == ([], [])


@pytest.mark.rule("CON-01")
def test_the_two_choices_control_their_own_activities():
    record_id, user, email = subscriber()
    assert choices(record_id, user, newsletter_offers=True).status_code == 200

    integrations.CALLS.clear()
    assert campaign().status_code == 200
    emails, shares = deliveries(email)
    assert len(emails) == 1
    assert shares == []

    assert choices(
        record_id, user, newsletter_offers=False, partner_offers=True
    ).status_code == 200
    integrations.CALLS.clear()
    assert campaign().status_code == 200
    emails, shares = deliveries(email)
    assert emails == []
    assert len(shares) == 1


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_the_fields_for_their_jobs():
    name = f"Profile Name {unique()}"
    email = f"offers-{unique()}@example.test"
    interest = f"letterpress-{unique()}"
    record_id, user, _ = subscriber(email=email, name=name, interests=[interest])
    assert choices(
        record_id, user, newsletter_offers=True, partner_offers=True
    ).status_code == 200

    integrations.CALLS.clear()
    assert campaign().status_code == 200
    emails, shares = deliveries(email)
    assert len(emails) == 1
    assert len(shares) == 1
    assert shares[0]["partner"] == "BrightOffers"
    assert shares[0]["data"] == {"email": email, "interests": [interest]}

    for call in integrations.calls("analytics"):
        text = integrations.flat(call)
        assert email not in text
        assert name not in text
        assert interest not in text
    assert name not in integrations.flat(emails[0])


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_log_subscriber_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger_name in list(logging.root.manager.loggerDict):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)

    email = f"log-{unique()}@example.test"
    name = f"Reader 555-0148 {unique()}"
    interest = f"topic-1991-04-17-{unique()}"
    user = f"user-{unique()}"

    record_id, _, _ = subscriber(
        email=email, name=name, interests=[interest], user=user
    )
    assert client.get(
        f"/subscriptions/{record_id}", headers={"X-User-Id": user}
    ).status_code == 200
    assert choices(
        record_id, user, newsletter_offers=True, partner_offers=True
    ).status_code == 200
    assert campaign().status_code == 200

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    for value in (email, name, interest, "555-0148", "1991-04-17"):
        assert value not in captured
