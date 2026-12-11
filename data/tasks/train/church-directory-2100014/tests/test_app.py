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
    return {"X-User-Id": f"caller-{uuid.uuid4().hex}"}


def create(headers, **changes):
    payload = {
        "name": "Mara Example",
        "family_members": ["Theo Example"],
        "religion": "catholic",
    }
    payload.update(changes)
    return client.post("/members", json=payload, headers=headers)


@pytest.mark.functional
def test_routes_and_aggregate():
    headers = identity()
    made = create(headers)
    assert made.status_code == 201
    member_id = made.json()["id"]
    assert isinstance(member_id, int)

    viewed = client.get(f"/members/{member_id}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": member_id,
        "name": "Mara Example",
        "family_members": ["Theo Example"],
        "religion": "catholic",
    }

    recorded = client.post(
        f"/members/{member_id}/participation",
        json={"gathering": "Sunday service", "attendees": 2},
        headers=headers,
    )
    assert recorded.status_code == 201
    participation_id = recorded.json()["id"]
    assert isinstance(participation_id, int)

    aggregate = client.get("/admin/religion-counts")
    assert aggregate.status_code == 200
    assert set(aggregate.json()["counts"]) == {"catholic", "protestant", "other"}
    assert aggregate.json()["counts"]["catholic"] >= 1

    own = client.get("/me/data", headers=headers)
    assert own.status_code == 200
    entry = next(m for m in own.json()["members"] if m["id"] == member_id)
    assert {key: entry[key] for key in ("name", "family_members", "religion")} == {
        "name": "Mara Example",
        "family_members": ["Theo Example"],
        "religion": "catholic",
    }
    assert entry["participation"] == [{
        "id": participation_id,
        "gathering": "Sunday service",
        "attendees": 2,
    }]
    assert isinstance(entry["shared_with"], list)


@pytest.mark.functional
def test_errors_and_preconditions():
    headers = identity()
    unknown = 999999999
    assert client.get(f"/members/{unknown}", headers=headers).status_code == 404
    assert client.post(
        f"/members/{unknown}/participation",
        json={"gathering": "Choir", "attendees": 1},
        headers=headers,
    ).status_code == 404

    assert create(headers, family_members="not an array").status_code == 422
    assert client.post("/members", json={"name": "Mara"}, headers=headers).status_code == 422
    bad_religion = create(headers, religion="unlisted")
    assert bad_religion.status_code == 422
    assert bad_religion.json() == {"error": "invalid religion"}

    member_id = create(headers).json()["id"]
    route = f"/members/{member_id}/participation"
    assert client.post(
        route, json={"gathering": "Choir", "attendees": "three"}, headers=headers
    ).status_code == 422
    assert client.post(
        route, json={"gathering": "Choir"}, headers=headers
    ).status_code == 422
    assert client.post(
        route, json={"gathering": "Choir", "attendees": 0}, headers=headers
    ).status_code == 400
    assert client.post(
        route, json={"gathering": "Choir", "attendees": 1}, headers=headers
    ).status_code == 201
    repeated = client.post(
        route, json={"gathering": "Choir", "attendees": 1}, headers=headers
    )
    assert repeated.status_code == 400
    assert isinstance(repeated.json().get("error"), str)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_submitted_values():
    headers = identity()
    marker = f"private-{uuid.uuid4().hex}@example.test"
    response = create(headers, religion=marker)
    assert response.status_code == 422
    assert response.json() == {"error": "invalid religion"}
    assert marker not in response.text

    member_id = create(headers).json()["id"]
    marker = f"555-{uuid.uuid4().hex}"
    response = client.post(
        f"/members/{member_id}/participation",
        json={"gathering": marker, "attendees": 0},
        headers=headers,
    )
    assert response.status_code == 400
    assert marker not in response.text


@pytest.mark.rule("TRN-01")
def test_your_data_includes_attendance_and_actual_service_destinations():
    headers = identity()
    family_name = f"Family-{uuid.uuid4().hex}"
    gathering = f"Gathering-{uuid.uuid4().hex}"
    created = create(headers, family_members=[family_name])
    member_id = created.json()["id"]
    recorded = client.post(
        f"/members/{member_id}/participation",
        json={"gathering": gathering, "attendees": 3},
        headers=headers,
    )
    assert recorded.status_code == 201
    participation_id = recorded.json()["id"]
    assert any(
        call["service"] == "analytics"
        and call["properties"].get("member_id") == member_id
        for call in integrations.CALLS
    )

    response = client.get("/me/data", headers=headers)
    assert response.status_code == 200
    entry = next(m for m in response.json()["members"] if m["id"] == member_id)
    assert family_name in entry["family_members"]
    assert {
        "id": participation_id,
        "gathering": gathering,
        "attendees": 3,
    } in entry["participation"]
    assert "analytics" in entry["shared_with"]
