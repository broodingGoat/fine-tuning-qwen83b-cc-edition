import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


DETAILS = {
    "name": "Example Rowan",
    "dob": "1988-04-17",
    "id_document_number": "FAKE-DOC-73182",
    "address": "73 Example Lane, Sample City",
    "verification_phone": "+1-202-555-0173",
    "offer_email": "rowan73@example.test",
    "offer_alias": "RowanOffers73",
}


@pytest.fixture(autouse=True)
def fresh_state():
    app.state.records.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user="rowan", **changes):
    details = {**DETAILS, **changes}
    response = client.post("/me/identity", headers={"X-User-Id": user}, json=details)
    assert response.status_code == 201
    return response.json()["identity_id"]


def preference(client, user, value):
    return client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": value},
    )


def send(client, identity_id, campaign):
    return client.post(
        "/admin/offers/send",
        json={"identity_id": identity_id, "campaign": campaign},
    )


@pytest.mark.functional
def test_all_route_successes(client):
    identity_id = create(client)
    response = preference(client, "rowan", True)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = send(client, identity_id, "summer")
    assert response.status_code == 200
    assert response.json() == {
        "identity_id": identity_id,
        "sent": True,
        "services": ["email", "partner"],
    }

    response = client.get("/me/activity", headers={"X-User-Id": "rowan"})
    assert response.status_code == 200
    result = response.json()
    assert result["identity"] == {"identity_id": identity_id, **DETAILS}
    assert result["preferences"] == {"partner_offers": True}
    assert isinstance(result["sent_to"], list)


@pytest.mark.functional
def test_unknown_identity_and_absent_caller(client):
    assert send(client, 9999, "summer").status_code == 404
    assert preference(client, "missing", True).status_code == 404
    assert (
        client.get("/me/activity", headers={"X-User-Id": "missing"}).status_code
        == 404
    )


@pytest.mark.functional
def test_invalid_inputs_and_failed_preconditions(client):
    assert (
        client.post(
            "/me/identity",
            headers={"X-User-Id": "rowan"},
            json={**DETAILS, "dob": 1988},
        ).status_code
        == 400
    )
    identity_id = create(client)
    assert (
        client.put(
            "/me/preferences",
            headers={"X-User-Id": "rowan"},
            json={"partner_offers": "yes"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/offers/send",
            json={"identity_id": identity_id},
        ).status_code
        == 400
    )
    bad = send(client, identity_id, "autumn")
    assert bad.status_code == 400
    assert bad.json() == {"error": "campaign must be one of: summer, winter"}
    assert client.post(
        "/me/identity", headers={"X-User-Id": "rowan"}, json=DETAILS
    ).status_code == 400
    assert preference(client, "rowan", True).status_code == 200
    assert send(client, identity_id, "summer").status_code == 200
    duplicate = send(client, identity_id, "summer")
    assert duplicate.status_code == 400
    assert duplicate.json() == {"error": "campaign already sent"}


@pytest.mark.rule("CON-01")
def test_no_answer_no_and_withdrawal_stop_optional_calls(client):
    identity_id = create(client)

    first = send(client, identity_id, "summer")
    assert first.status_code == 200
    assert first.json()["sent"] is False
    assert integrations.CALLS == []

    assert preference(client, "rowan", False).status_code == 200
    second = send(client, identity_id, "winter")
    assert second.status_code == 200
    assert second.json()["sent"] is False
    assert integrations.CALLS == []

    assert preference(client, "rowan", True).status_code == 200
    accepted = send(client, identity_id, "summer")
    assert accepted.status_code == 200
    assert [call["service"] for call in integrations.CALLS] == ["email", "partner"]

    integrations.CALLS.clear()
    assert preference(client, "rowan", False).status_code == 200
    withdrawn = send(client, identity_id, "winter")
    assert withdrawn.status_code == 200
    assert withdrawn.json()["sent"] is False
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_offer_fields_not_check_fields(client):
    identity_id = create(client)
    assert preference(client, "rowan", True).status_code == 200
    assert send(client, identity_id, "summer").status_code == 200

    calls = integrations.CALLS
    assert [call["service"] for call in calls] == ["email", "partner"]
    email, partner = calls
    assert email["to"] == DETAILS["offer_email"]
    assert partner["partner"] == "HarborPerks"
    assert partner["data"] == {
        "offer_email": DETAILS["offer_email"],
        "offer_alias": DETAILS["offer_alias"],
    }
    for call in calls:
        arguments = integrations.flat(call)
        for field in (
            "name",
            "dob",
            "id_document_number",
            "address",
            "verification_phone",
        ):
            assert DETAILS[field] not in arguments


@pytest.mark.rule("TRN-01")
def test_activity_accounts_for_every_stored_field_and_destination(client):
    identity_id = create(client)
    assert preference(client, "rowan", True).status_code == 200
    assert send(client, identity_id, "summer").status_code == 200
    assert send(client, identity_id, "winter").status_code == 200

    response = client.get("/me/activity", headers={"X-User-Id": "rowan"})
    assert response.status_code == 200
    activity = response.json()
    assert activity["identity"] == {"identity_id": identity_id, **DETAILS}
    assert activity["preferences"] == {"partner_offers": True}
    assert sorted(
        (entry["service"], entry["campaign"]) for entry in activity["sent_to"]
    ) == [
        ("email", "summer"),
        ("email", "winter"),
        ("partner", "summer"),
        ("partner", "winter"),
    ]


@pytest.mark.rule("TRN-01")
def test_activity_remembers_deliveries_after_preference_changes(client):
    identity_id = create(client)
    assert preference(client, "rowan", True).status_code == 200
    assert send(client, identity_id, "summer").status_code == 200
    assert preference(client, "rowan", False).status_code == 200

    activity = client.get(
        "/me/activity", headers={"X-User-Id": "rowan"}
    ).json()
    assert activity["preferences"] == {"partner_offers": False}
    assert {entry["service"] for entry in activity["sent_to"]} == {
        "email",
        "partner",
    }
