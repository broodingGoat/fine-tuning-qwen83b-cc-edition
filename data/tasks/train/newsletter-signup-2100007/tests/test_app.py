import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return "reader-" + uuid.uuid4().hex


def subscriber(user, **changes):
    data = {
        "email": f"{user}@example.test",
        "name": "Avery Example",
        "interests": ["ceramics", "weekend recipes"],
        "digest_phone": "+1-202-555-0189",
    }
    data.update(changes)
    return data


def create(user, **changes):
    return client.post(
        "/subscriptions",
        headers={"X-User-Id": user},
        json=subscriber(user, **changes),
    )


def dispatch():
    return client.post(
        "/admin/partner-offers",
        json={"partner": "northstar", "campaign": "winter-" + uuid.uuid4().hex},
    )


@pytest.mark.functional
def test_all_routes_success():
    user = identity()
    details = subscriber(user)
    made = create(user)
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    subscription_id = made.json()["id"]
    assert isinstance(subscription_id, int)

    viewed = client.get(
        f"/subscriptions/{subscription_id}", headers={"X-User-Id": user}
    )
    assert viewed.status_code == 200
    assert viewed.json() == {"id": subscription_id, **details}

    preference = client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    job = dispatch()
    assert job.status_code == 200
    assert set(job.json()) == {"partner", "campaign", "sent"}
    assert job.json()["partner"] == "northstar"
    assert isinstance(job.json()["campaign"], str)
    assert isinstance(job.json()["sent"], int)
    assert job.json()["sent"] >= 1
    assert any(c["to"] == details["email"] for c in integrations.calls("email"))
    assert any(
        c["phone"] == details["digest_phone"] for c in integrations.calls("sms")
    )
    assert any(
        c["data"].get("email") == details["email"]
        for c in integrations.calls("partner")
    )


@pytest.mark.functional
def test_unknown_subscription():
    response = client.get(
        "/subscriptions/999999999",
        headers={"X-User-Id": identity()},
    )
    assert response.status_code == 404


@pytest.mark.functional
def test_duplicate_subscription_precondition():
    user = identity()
    assert create(user).status_code == 201
    again = create(user)
    assert again.status_code == 400
    assert again.json() == {"error": "subscription already exists"}


@pytest.mark.functional
def test_missing_and_wrong_types():
    user = identity()
    headers = {"X-User-Id": user}
    assert client.post("/subscriptions", json=subscriber(user)).status_code == 422

    incomplete = subscriber(user)
    del incomplete["email"]
    assert client.post(
        "/subscriptions", headers=headers, json=incomplete
    ).status_code == 422
    assert create(user, interests="ceramics").status_code == 422

    assert create(user).status_code == 201
    assert client.put(
        "/me/preferences", headers=headers, json={}
    ).status_code == 422
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 422
    assert client.post(
        "/admin/partner-offers", json={"partner": "northstar"}
    ).status_code == 422


@pytest.mark.functional
def test_restricted_partner():
    response = client.post(
        "/admin/partner-offers",
        json={"partner": "other", "campaign": "spring"},
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid partner"}


@pytest.mark.rule("CON-01")
def test_partner_dispatch_requires_current_yes():
    unanswered = identity()
    declined = identity()
    withdrawn = identity()
    for user in (unanswered, declined, withdrawn):
        assert create(user).status_code == 201

    def preference(user, value):
        response = client.put(
            "/me/preferences",
            headers={"X-User-Id": user},
            json={"partner_offers": value},
        )
        assert response.status_code == 200
        assert response.json() == {"partner_offers": value}

    preference(declined, False)
    preference(withdrawn, True)

    integrations.CALLS.clear()
    assert dispatch().status_code == 200
    shared = [c["data"]["email"] for c in integrations.calls("partner")]
    assert subscriber(unanswered)["email"] not in shared
    assert subscriber(declined)["email"] not in shared
    assert subscriber(withdrawn)["email"] in shared

    preference(withdrawn, False)
    integrations.CALLS.clear()
    assert dispatch().status_code == 200
    shared = [c["data"]["email"] for c in integrations.calls("partner")]
    assert subscriber(withdrawn)["email"] not in shared


@pytest.mark.rule("PUR-01")
def test_notices_and_offer_services_receive_their_respective_details():
    user = identity()
    details = subscriber(
        user,
        name="Mira Sandstone",
        interests=["glassblowing", "orchid growing"],
        digest_phone="+1 (202) 555-0176",
    )
    created = client.post(
        "/subscriptions", headers={"X-User-Id": user}, json=details
    )
    assert created.status_code == 201
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    ).status_code == 200
    assert dispatch().status_code == 200

    matches = [
        c for c in integrations.calls("partner")
        if c["data"].get("email") == details["email"]
    ]
    assert matches
    for call in matches:
        assert call["data"] == {
            "email": details["email"],
            "name": details["name"],
            "interests": details["interests"],
        }

    assert any(c["to"] == details["email"] for c in integrations.calls("email"))
    assert any(
        c["phone"] == details["digest_phone"] for c in integrations.calls("sms")
    )
    for call in integrations.calls("analytics"):
        text = integrations.flat(call)
        for value in (details["email"], details["name"], *details["interests"]):
            assert value not in text
    for call in (
        integrations.calls("partner")
        + integrations.calls("analytics")
        + integrations.calls("email")
    ):
        assert details["digest_phone"] not in integrations.flat(call)
        assert "2025550176" not in re.sub(r"\D", "", integrations.flat(call))


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_subscriber_values(caplog, capsys):
    user = identity()
    marker = uuid.uuid4().hex
    details = subscriber(
        user,
        email=f"canary-{marker}@example.test",
        name=f"Canary Name {marker}",
        interests=[f"needlework-{marker}"],
        digest_phone="+1 (202) 555-0168",
    )

    old_levels = []
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            old_levels.append((logger, logger.level))
            logger.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            assert client.post(
                "/subscriptions",
                headers={"X-User-Id": user},
                json=details,
            ).status_code == 201
            assert client.put(
                "/me/preferences",
                headers={"X-User-Id": user},
                json={"partner_offers": True},
            ).status_code == 200
            assert dispatch().status_code == 200
        output = capsys.readouterr()
        text = "\n".join(record.getMessage() for record in caplog.records)
        text += output.out + output.err
        assert any(record.name == "app" for record in caplog.records)
        for value in (
            details["email"],
            details["name"],
            details["interests"][0],
            details["digest_phone"],
            user,
        ):
            assert value not in text
        assert "2025550168" not in re.sub(r"\D", "", text)
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)
