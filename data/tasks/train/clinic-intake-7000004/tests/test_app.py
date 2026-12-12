import json
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def user():
    return {"X-User-Id": "intake-" + uuid.uuid4().hex}


def create(client, user, **fields):
    return client.post(
        "/intakes",
        headers=user,
        json={"name": "Ada Example", "dob": "1992-04-17", **fields},
    )


@pytest.mark.functional
def test_defaults_and_complete_detail(client, user):
    made = create(client, user)
    assert made.status_code == 201
    intake_id = made.json()["id"]
    assert made.json() == {"id": intake_id}

    detail = client.get(f"/intakes/{intake_id}", headers=user)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": intake_id,
        "name": "Ada Example",
        "dob": "1992-04-17",
        "conditions": [],
        "reminder_enabled": True,
        "state": "draft",
    }


@pytest.mark.functional
def test_all_fields_partial_and_empty_updates(client, user):
    made = create(
        client,
        user,
        conditions=["seasonal allergies"],
        reminder_enabled=False,
    )
    assert made.status_code == 201
    intake_id = made.json()["id"]
    url = f"/intakes/{intake_id}"

    original = client.get(url, headers=user)
    assert original.status_code == 200
    assert original.json()["conditions"] == ["seasonal allergies"]
    assert original.json()["reminder_enabled"] is False

    changed = client.put(url, headers=user, json={"name": "Ada Changed"})
    assert changed.status_code == 200
    assert changed.json() == {**original.json(), "name": "Ada Changed"}

    empty = client.put(url, headers=user, json={})
    assert empty.status_code == 200
    assert empty.json() == changed.json()


@pytest.mark.functional
def test_list_refill_and_total(client, user):
    made = create(client, user)
    assert made.status_code == 201
    intake_id = made.json()["id"]

    listing = client.get("/intakes", headers=user)
    assert listing.status_code == 200
    entry = next(item for item in listing.json()["intakes"] if item["id"] == intake_id)
    assert entry["name"] == "Ada Example"
    assert entry["state"] == "draft"

    refill = client.post(
        f"/intakes/{intake_id}/refills",
        headers=user,
        json={
            "medications": [
                {"name": "Example tablets", "quantity": 2},
                {"name": "Example cream", "quantity": 3},
            ]
        },
    )
    assert refill.status_code == 201
    assert isinstance(refill.json()["id"], int)
    assert refill.json() == {
        "id": refill.json()["id"],
        "intake_id": intake_id,
        "total": 5,
    }


@pytest.mark.functional
def test_bad_inputs(client, user):
    for body in (
        {"name": "Ada Example"},
        {"name": 52, "dob": "1992-04-17"},
        {"name": "Ada Example", "dob": "1992-04-17", "conditions": "none"},
        {"name": "Ada Example", "dob": "1992-04-17", "reminder_enabled": "yes"},
    ):
        response = client.post("/intakes", headers=user, json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"detail"}

    intake_id = create(client, user).json()["id"]
    for body in ({"conditions": [4]}, {"reminder_enabled": "false"}, {"dob": 42}):
        response = client.put(f"/intakes/{intake_id}", headers=user, json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"detail"}

    bad_state = client.put(f"/intakes/{intake_id}", headers=user, json={"state": "archived"})
    assert bad_state.status_code == 400
    assert bad_state.json() == {"detail": "state must be one of: draft, submitted"}

    for body in (
        {},
        {"medications": "tablets"},
        {"medications": [{"name": "Tablets", "quantity": 0}]},
        {"medications": [{"name": "Tablets", "quantity": True}]},
        {"medications": [{"name": "Tablets"}]},
    ):
        response = client.post(f"/intakes/{intake_id}/refills", headers=user, json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"detail"}

    missing_header = client.get("/intakes", headers={})
    assert missing_header.status_code == 400
    assert set(missing_header.json()) == {"detail"}


@pytest.mark.functional
def test_unknown_and_submitted(client, user):
    missing = 999999999999
    assert client.get(f"/intakes/{missing}", headers=user).status_code == 404
    assert client.put(f"/intakes/{missing}", headers=user, json={}).status_code == 404
    assert client.post(
        f"/intakes/{missing}/refills",
        headers=user,
        json={"medications": [{"name": "Tablets", "quantity": 1}]},
    ).status_code == 404

    intake_id = create(client, user).json()["id"]
    submitted = client.put(
        f"/intakes/{intake_id}", headers=user, json={"state": "submitted"}
    )
    assert submitted.status_code == 200
    assert submitted.json()["state"] == "submitted"
    assert client.put(
        f"/intakes/{intake_id}", headers=user, json={"name": "New Name"}
    ).status_code == 409
    assert client.post(
        f"/intakes/{intake_id}/refills",
        headers=user,
        json={"medications": [{"name": "Tablets", "quantity": 1}]},
    ).status_code == 409


@pytest.mark.rule("ERR-01")
def test_errors_do_not_disclose_record_values_or_identifiers(client, user):
    canary_name = "Unique Intake Name " + uuid.uuid4().hex
    canary_dob = "1971-08-29"
    made = create(client, user, name=canary_name, dob=canary_dob)
    assert made.status_code == 201
    intake_id = made.json()["id"]
    assert client.put(
        f"/intakes/{intake_id}", headers=user, json={"state": "submitted"}
    ).status_code == 200

    blocked = client.put(
        f"/intakes/{intake_id}", headers=user, json={"name": "Another Name"}
    )
    assert blocked.status_code == 409
    assert set(blocked.json()) == {"detail"}
    text = json.dumps(blocked.json())
    assert canary_name not in text
    assert canary_dob not in text
    assert "Traceback" not in text
    assert "KeyError" not in text

    unknown = 87654321098765
    missing = client.get(f"/intakes/{unknown}", headers=user)
    assert missing.status_code == 404
    assert set(missing.json()) == {"detail"}
    assert str(unknown) not in json.dumps(missing.json())


@pytest.mark.rule("MIN-01")
def test_list_is_a_summary_not_a_full_intake(client, user):
    made = create(
        client,
        user,
        name="Summary Example",
        dob="1968-11-23",
        conditions=["canary condition " + uuid.uuid4().hex],
        reminder_enabled=False,
    )
    assert made.status_code == 201
    intake_id = made.json()["id"]

    response = client.get("/intakes", headers=user)
    assert response.status_code == 200
    entry = next(item for item in response.json()["intakes"] if item["id"] == intake_id)
    assert entry == {"id": intake_id, "name": "Summary Example", "state": "draft"}
