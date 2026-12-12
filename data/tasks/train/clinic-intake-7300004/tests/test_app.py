import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers():
    return {"X-User-Id": "clinic-user-example"}


def create(**changes):
    body = {"name": "Avery Example", "dob": "1992-03-17", "conditions": "ongoing"}
    body.update(changes)
    response = client.post("/intakes", json=body, headers=headers())
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]


def parts(intake_id, items):
    return client.post(
        f"/intakes/{intake_id}/parts-requests",
        json={"items": items},
        headers=headers(),
    )


@pytest.mark.functional
def test_create_and_read_defaults_and_supplied_optionals():
    first = create()
    response = client.get(f"/intakes/{first}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": first,
        "name": "Avery Example",
        "dob": "1992-03-17",
        "conditions": "ongoing",
        "medications": None,
        "revision_count": 0,
    }

    second = create(medications="Example tablets", revision_count=3)
    response = client.get(f"/intakes/{second}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": second,
        "name": "Avery Example",
        "dob": "1992-03-17",
        "conditions": "ongoing",
        "medications": "Example tablets",
        "revision_count": 3,
    }


@pytest.mark.functional
def test_partial_and_empty_updates():
    intake_id = create(medications="Initial tablets", revision_count=2)
    url = f"/intakes/{intake_id}"
    expected = {
        "id": intake_id,
        "name": "Blair Example",
        "dob": "1992-03-17",
        "conditions": "ongoing",
        "medications": "Initial tablets",
        "revision_count": 2,
    }
    changed = client.put(url, json={"name": "Blair Example"}, headers=headers())
    assert changed.status_code == 200
    assert changed.json() == expected

    unchanged = client.put(url, json={}, headers=headers())
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_parts_request_and_your_data_routes():
    intake_id = create()
    items = [
        {"code": "HISTORY-SHEET", "quantity": 2},
        {"code": "MEDICATION-SHEET", "quantity": 3},
    ]
    response = parts(intake_id, items)
    assert response.status_code == 200
    part = response.json()
    assert set(part) == {"id", "intake_id", "items", "total"}
    assert isinstance(part["id"], int)
    assert part["intake_id"] == intake_id
    assert part["items"] == items
    assert part["total"] == 5
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "parts_request_created",
        "properties": {"intake_id": intake_id, "total": 5},
    }]

    response = client.get(f"/intakes/{intake_id}/your-data", headers=headers())
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"record", "parts_requests", "deliveries"}
    assert data["record"] == client.get(
        f"/intakes/{intake_id}", headers=headers()
    ).json()
    assert data["parts_requests"] == [part]
    assert isinstance(data["deliveries"], list)


@pytest.mark.functional
def test_invalid_inputs_and_precondition():
    error(client.post(
        "/intakes",
        json={"name": "Avery Example", "conditions": "ongoing"},
        headers=headers(),
    ), 400)
    error(client.post(
        "/intakes",
        json={
            "name": "Avery Example", "dob": "1992-03-17",
            "conditions": "ongoing", "revision_count": "two",
        },
        headers=headers(),
    ), 400)
    error(client.post(
        "/intakes",
        json={
            "name": "Avery Example", "dob": "1992-03-17",
            "conditions": "unknown",
        },
        headers=headers(),
    ), 400)

    intake_id = create()
    url = f"/intakes/{intake_id}"
    error(client.put(url, json={"medications": 42}, headers=headers()), 400)
    error(client.put(url, json={"conditions": "unknown"}, headers=headers()), 400)
    error(client.post(
        f"{url}/parts-requests", json={}, headers=headers()
    ), 400)
    error(parts(intake_id, [{"code": "HISTORY-SHEET", "quantity": "two"}]), 400)
    error(parts(intake_id, [{"code": "HISTORY-SHEET", "quantity": 0}]), 400)

    none_id = create(conditions="none")
    error(parts(none_id, [{"code": "HISTORY-SHEET", "quantity": 1}]), 400)


@pytest.mark.functional
def test_unknown_ids_and_missing_header():
    unknown = 987654321
    error(client.get(f"/intakes/{unknown}", headers=headers()), 404)
    error(client.put(
        f"/intakes/{unknown}", json={}, headers=headers()
    ), 404)
    error(parts(unknown, [{"code": "HISTORY-SHEET", "quantity": 1}]), 404)
    error(client.get(
        f"/intakes/{unknown}/your-data", headers=headers()
    ), 404)

    intake_id = create()
    error(client.get(f"/intakes/{intake_id}"), 400)
    error(client.get(f"/intakes/{intake_id}/your-data"), 400)


@pytest.mark.rule("ERR-01")
def test_precondition_error_does_not_echo_intake_values():
    name = "Distinctive Canary Example"
    dob = "1983-07-29"
    intake_id = create(name=name, dob=dob, conditions="none")
    response = parts(intake_id, [{"code": "HISTORY-SHEET", "quantity": 1}])
    error(response, 400)
    detail = response.json()["detail"]
    assert name not in detail
    assert dob not in detail
    assert "Traceback" not in detail


@pytest.mark.rule("TRN-01")
def test_your_data_lists_every_request_and_delivery():
    intake_id = create(
        name="Taylor Example",
        medications="Example medication",
        revision_count=4,
    )
    first = parts(intake_id, [{"code": "HISTORY-SHEET", "quantity": 2}])
    second = parts(intake_id, [{"code": "MEDICATION-SHEET", "quantity": 1}])
    assert first.status_code == second.status_code == 200
    assert len(integrations.calls("analytics")) == 2

    response = client.get(f"/intakes/{intake_id}/your-data", headers=headers())
    assert response.status_code == 200
    data = response.json()
    assert data["record"] == {
        "id": intake_id,
        "name": "Taylor Example",
        "dob": "1992-03-17",
        "conditions": "ongoing",
        "medications": "Example medication",
        "revision_count": 4,
    }
    assert data["parts_requests"] == [first.json(), second.json()]
    assert data["deliveries"] == [
        {"service": "analytics", "fields": ["intake_id", "total"]},
        {"service": "analytics", "fields": ["intake_id", "total"]},
    ]
