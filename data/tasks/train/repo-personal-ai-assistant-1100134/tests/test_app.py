import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def session():
    integrations.CALLS.clear()
    client = TestClient(app)
    headers = {"X-User-Id": f"test-{uuid.uuid4()}"}
    return client, headers


def profile(**changes):
    details = {
        "display_name": "Mira Example",
        "city": "Northport",
        "offer_email": "mira@example.test",
        "reminder_phone": "+1-202-555-0147",
    }
    details.update(changes)
    return details


def create(client, headers, **changes):
    response = client.post("/profile", headers=headers, json=profile(**changes))
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_profile_and_choice_routes(session):
    client, headers = session
    created = create(client, headers)
    assert created == {**profile(), "partner_offers": False}

    response = client.get("/profile", headers=headers)
    assert response.status_code == 200
    assert response.json() == created

    response = client.get("/choices", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": False}

    response = client.patch(
        "/choices", headers=headers, json={"partner_offers": True}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}
    assert client.get("/choices", headers=headers).json() == {
        "partner_offers": True
    }


@pytest.mark.functional
def test_calendar_reminder(session):
    client, headers = session
    create(client, headers)
    response = client.post(
        "/calendar",
        headers=headers,
        json={"title": "Meet the architect", "starts_at": "2027-01-12T14:30:00"},
    )
    assert response.status_code == 200
    entry = response.json()
    assert entry["title"] == "Meet the architect"
    assert entry["starts_at"] == "2027-01-12T14:30:00"
    assert isinstance(entry["event_id"], int)

    response = client.post(
        f"/calendar/{entry['event_id']}/remind", headers=headers
    )
    assert response.status_code == 200
    assert response.json() == {"event_id": entry["event_id"], "status": "sent"}
    texts = integrations.calls("sms")
    assert len(texts) == 1
    assert texts[0]["phone"] == profile()["reminder_phone"]
    assert entry["title"] in texts[0]["text"]
    assert entry["starts_at"] in texts[0]["text"]


@pytest.mark.functional
def test_enabled_local_offers(session):
    client, headers = session
    create(client, headers, partner_offers=True)
    response = client.post("/offers/send", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"status": "shared"}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "local-deals"
    assert profile()["offer_email"] in integrations.flat(calls[0])
    assert profile()["city"] in integrations.flat(calls[0])


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_submit_offers(session):
    client, headers = session
    create(client, headers)
    assert client.get("/choices", headers=headers).json() == {
        "partner_offers": False
    }
    response = client.post("/offers/send", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"status": "skipped"}
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_submission(session):
    client, headers = session
    create(client, headers, partner_offers=True)
    assert client.post("/offers/send", headers=headers).json() == {
        "status": "shared"
    }
    assert len(integrations.calls("partner")) == 1

    response = client.patch(
        "/choices", headers=headers, json={"partner_offers": False}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": False}
    assert client.get("/choices", headers=headers).json() == {
        "partner_offers": False
    }
    assert client.post("/offers/send", headers=headers).json() == {
        "status": "skipped"
    }
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_services_receive_details_for_their_respective_jobs(session):
    client, headers = session
    details = profile(
        offer_email="offers-only@example.test",
        reminder_phone="+1-303-555-0196",
        city="Westhaven",
        partner_offers=True,
    )
    create(client, headers, **details)
    entry = client.post(
        "/calendar",
        headers=headers,
        json={"title": "Studio review", "starts_at": "2027-02-03T09:00:00"},
    ).json()
    assert client.post(
        f"/calendar/{entry['event_id']}/remind", headers=headers
    ).status_code == 200
    assert client.post("/offers/send", headers=headers).status_code == 200

    texts = integrations.calls("sms")
    shares = integrations.calls("partner")
    assert len(texts) == len(shares) == 1
    assert texts[0]["phone"] == details["reminder_phone"]
    assert details["offer_email"] not in integrations.flat(texts[0])
    assert details["city"] not in integrations.flat(texts[0])

    share = integrations.flat(shares[0])
    assert details["offer_email"] in share
    assert details["city"] in share
    assert details["reminder_phone"] not in share
    assert "Studio review" not in share
