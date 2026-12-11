import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    app.state.contacts.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()
    with TestClient(app) as test_client:
        yield test_client


def contact(client, *, owner="staff-47", choice=None, name="Avery Example",
            email="avery@example.test", phone="202-555-0147",
            company="Example Workshop"):
    payload = {
        "owner_user_id": owner,
        "name": name,
        "email": email,
        "phone": phone,
        "company": company,
    }
    if choice is not None:
        payload["offers_choice"] = choice
    response = client.post("/admin/contacts", json=payload)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def staff(owner="staff-47"):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_all_routes_and_exact_responses(client):
    cid = contact(client)
    read = client.get(f"/contacts/{cid}/offers-choice", headers=staff())
    assert read.status_code == 200
    assert read.json() == {"id": cid, "offers_choice": None}

    change = client.patch(
        f"/contacts/{cid}/offers-choice",
        headers=staff(),
        json={"offers_choice": "yes"},
    )
    assert change.status_code == 200
    assert change.json() == {"id": cid, "offers_choice": "yes"}

    sent = client.post("/admin/offers/share", json={"partner": "town_offers"})
    assert sent.status_code == 200
    assert sent.json() == {"partner": "town_offers", "shared_count": 1}
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "town_offers",
        "data": {"contacts": [{
            "name": "Avery Example",
            "email": "avery@example.test",
            "company": "Example Workshop",
        }]},
    }]


@pytest.mark.functional
def test_unknown_and_unassigned_contact_ids(client):
    cid = contact(client, owner="another-staff")
    for route in (f"/contacts/{cid}/offers-choice",
                  "/contacts/999999/offers-choice"):
        response = client.get(route, headers=staff())
        assert response.status_code == 404
        response = client.patch(
            route, headers=staff(), json={"offers_choice": "yes"}
        )
        assert response.status_code == 404


@pytest.mark.functional
def test_bad_inputs_and_precondition(client):
    assert client.post("/admin/contacts", json={
        "owner_user_id": "staff-47", "name": "Avery",
        "email": "a@example.test", "phone": 555, "company": "Workshop",
    }).status_code == 400
    assert client.post("/admin/contacts", json={
        "owner_user_id": "staff-47", "name": "Avery",
        "email": "a@example.test", "phone": "202-555-0147",
        "company": "Workshop", "offers_choice": "maybe",
    }).json() == {"error": "invalid offers_choice"}

    cid = contact(client, choice="no")
    assert client.patch(
        f"/contacts/{cid}/offers-choice", headers=staff(), json={}
    ).status_code == 400
    assert client.patch(
        f"/contacts/{cid}/offers-choice", headers=staff(),
        json={"offers_choice": 1}
    ).status_code == 400
    invalid = client.patch(
        f"/contacts/{cid}/offers-choice", headers=staff(),
        json={"offers_choice": "later"}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid offers_choice"}
    assert client.post("/admin/offers/share", json={"partner": 47}).status_code == 400
    assert client.post("/admin/offers/share", json={}).status_code == 400
    empty = client.post("/admin/offers/share", json={"partner": "town_offers"})
    assert empty.status_code == 400
    assert isinstance(empty.json().get("error"), str)
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_unanswered_choice_is_not_added_to_offer_sharing(client):
    unanswered = contact(
        client, name="Unanswered Example", email="unanswered@example.test"
    )
    approved = contact(
        client, name="Approved Example", email="approved@example.test",
        choice="yes",
    )
    assert unanswered != approved
    assert client.get(
        f"/contacts/{unanswered}/offers-choice", headers=staff()
    ).json()["offers_choice"] is None

    response = client.post("/admin/offers/share", json={"partner": "town_offers"})
    assert response.status_code == 200
    assert response.json()["shared_count"] == 1
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["data"]["contacts"] == [{
        "name": "Approved Example",
        "email": "approved@example.test",
        "company": "Example Workshop",
    }]


@pytest.mark.rule("CON-01")
def test_change_of_choice_takes_effect_on_next_share(client):
    cid = contact(client, choice="yes")
    assert client.post(
        "/admin/offers/share", json={"partner": "town_offers"}
    ).status_code == 200
    integrations.CALLS.clear()

    change = client.patch(
        f"/contacts/{cid}/offers-choice", headers=staff(),
        json={"offers_choice": "no"},
    )
    assert change.status_code == 200
    assert client.get(
        f"/contacts/{cid}/offers-choice", headers=staff()
    ).json()["offers_choice"] == "no"
    response = client.post("/admin/offers/share", json={"partner": "town_offers"})
    assert response.status_code == 400
    assert integrations.calls("partner") == []


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_contact_values(client, caplog, capsys):
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for logger in root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    values = (
        "Rowan Canary", "rowan47@example.test", "202-555-0198",
        "Canary Cabinetry",
    )
    with caplog.at_level(logging.DEBUG):
        cid = contact(
            client, owner="staff-canary",
            name=values[0], email=values[1], phone=values[2],
            company=values[3],
        )
        client.get(f"/contacts/{cid}/offers-choice",
                   headers=staff("staff-canary"))
        client.patch(
            f"/contacts/{cid}/offers-choice",
            headers=staff("staff-canary"),
            json={"offers_choice": "yes"},
        )
        client.post("/admin/offers/share", json={"partner": "town_offers"})

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for value in values:
        assert value not in recorded
