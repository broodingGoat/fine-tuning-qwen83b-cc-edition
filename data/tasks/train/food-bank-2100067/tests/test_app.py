import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def user():
    return {"X-User-Id": "client-" + uuid.uuid4().hex}


def registration(**changes):
    data = {
        "household_size": 3,
        "monthly_income": 8247,
        "address": "67 Sample Lane, Testville",
        "reminder_phone": "+1-202-555-0167",
    }
    data.update(changes)
    return data


def create(user, **changes):
    response = client.post("/registrations", headers=user, json=registration(**changes))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert type(response.json()["id"]) is int
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes(user):
    rid = create(user)

    response = client.get(f"/registrations/{rid}", headers=user)
    assert response.status_code == 200
    assert response.json() == {"id": rid, **registration(), "stage": "active"}

    response = client.put(
        f"/registrations/{rid}",
        headers=user,
        json={**registration(address="9 New Street"), "stage": "paused"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": rid, **registration(address="9 New Street"), "stage": "paused"
    }

    response = client.get("/my-data", headers=user)
    assert response.status_code == 200
    assert set(response.json()) == {"records"}
    assert len(response.json()["records"]) == 1
    entry = response.json()["records"][0]
    assert set(entry) == {
        "id", "owner_id", "household_size", "monthly_income",
        "address", "reminder_phone", "stage", "sent_to",
    }
    assert {k: v for k, v in entry.items() if k != "sent_to"} == {
        "id": rid,
        "owner_id": user["X-User-Id"],
        **registration(address="9 New Street"),
        "stage": "paused",
    }
    assert isinstance(entry["sent_to"], list)

    response = client.delete(f"/registrations/{rid}", headers=user)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}


@pytest.mark.functional
def test_unknown_ids(user):
    for method in (client.get, client.delete):
        assert method("/registrations/999999999", headers=user).status_code == 404
    assert client.put(
        "/registrations/999999999",
        headers=user,
        json={**registration(), "stage": "active"},
    ).status_code == 404


@pytest.mark.functional
def test_invalid_inputs_and_paused_precondition(user):
    assert client.post(
        "/registrations", headers=user, json={"address": "Example"}
    ).status_code == 400
    assert client.post(
        "/registrations", headers=user,
        json=registration(household_size="three"),
    ).status_code == 400

    rid = create(user)
    assert client.put(
        f"/registrations/{rid}", headers=user, json={"stage": "active"}
    ).status_code == 400
    assert client.put(
        f"/registrations/{rid}", headers=user,
        json={**registration(), "monthly_income": "unknown", "stage": "active"},
    ).status_code == 400
    response = client.put(
        f"/registrations/{rid}", headers=user,
        json={**registration(), "stage": "waiting"},
    )
    assert response.status_code == 400
    assert response.json() == {"error": "stage must be one of: active, paused"}

    assert client.put(
        f"/registrations/{rid}", headers=user,
        json={**registration(), "stage": "paused"},
    ).status_code == 200
    assert client.put(
        f"/registrations/{rid}", headers=user,
        json={**registration(address="Another address"), "stage": "active"},
    ).status_code == 409


@pytest.mark.rule("TRN-01")
def test_my_data_reports_every_held_field_and_destination(user):
    rid = create(user, address="67 Distinct Avenue", reminder_phone="+1-202-555-0189")
    assert {call["service"] for call in integrations.CALLS} == {"sms", "analytics"}

    response = client.get("/my-data", headers=user)
    assert response.status_code == 200
    assert response.json() == {
        "records": [{
            "id": rid,
            "owner_id": user["X-User-Id"],
            **registration(
                address="67 Distinct Avenue",
                reminder_phone="+1-202-555-0189",
            ),
            "stage": "active",
            "sent_to": ["sms", "analytics"],
        }]
    }


@pytest.mark.rule("DEL-01")
def test_deleted_registration_is_absent_from_data_report(user):
    rid = create(user)
    assert client.delete(f"/registrations/{rid}", headers=user).status_code == 200
    response = client.get("/my-data", headers=user)
    assert response.status_code == 200
    assert response.json() == {"records": []}
    assert client.get(f"/registrations/{rid}", headers=user).status_code == 404


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_own_registration_inputs(user):
    rid = create(
        user,
        address="67 Distinct Avenue",
        reminder_phone="+1-202-555-0189",
    )
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": "+1-202-555-0189",
        "text": "Registration received",
    }]
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "registry_created",
        "properties": {"record_id": rid},
    }]
