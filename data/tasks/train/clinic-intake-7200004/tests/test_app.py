import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
H = {"X-User-Id": "intake-tester"}
N = "Avery Example"
DOB = "1988-04-23"


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    body = {"name": N, "dob": DOB, "conditions": "Seasonal allergies"}
    body.update(changes)
    response = client.post("/intakes", json=body, headers=H)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def supply(rid, **changes):
    body = {
        "supply_type": "wound_care",
        "items": [{"name": "Gauze", "quantity": 2},
                  {"name": "Tape", "quantity": 3}],
    }
    body.update(changes)
    return client.post(f"/intakes/{rid}/supplies", json=body, headers=H)


def error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_create_and_detail():
    rid = create()
    response = client.get(f"/intakes/{rid}", headers=H)
    assert response.status_code == 200
    assert response.json() == {
        "id": rid, "name": N, "dob": DOB,
        "conditions": "Seasonal allergies", "medications": "",
        "needs_callback": False, "status": "open",
    }


@pytest.mark.functional
def test_all_fields_and_patch_merge():
    rid = create(medications="Cetirizine", needs_callback=True)
    before = client.get(f"/intakes/{rid}", headers=H)
    assert before.status_code == 200
    assert before.json()["medications"] == "Cetirizine"
    assert before.json()["needs_callback"] is True

    changed = client.patch(
        f"/intakes/{rid}", json={"conditions": "Hay fever"}, headers=H
    )
    assert changed.status_code == 200
    expected = {**before.json(), "conditions": "Hay fever"}
    assert changed.json() == expected

    unchanged = client.patch(f"/intakes/{rid}", json={}, headers=H)
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_supply_total_and_my_data_route():
    rid = create()
    response = supply(rid)
    assert response.status_code == 200
    item = response.json()
    assert item == {
        "id": item["id"], "intake_id": rid, "supply_type": "wound_care",
        "items": [{"name": "Gauze", "quantity": 2},
                  {"name": "Tape", "quantity": 3}],
        "total": 5,
    }
    data = client.get(f"/intakes/{rid}/my-data", headers=H)
    assert data.status_code == 200
    assert set(data.json()) == {"record", "supply_requests", "sent_to"}
    assert data.json()["record"]["id"] == rid


@pytest.mark.functional
def test_validation_and_precondition():
    error(client.post("/intakes", json={"name": N, "dob": DOB}, headers=H), 400)
    error(client.post("/intakes", json={
        "name": N, "dob": DOB, "conditions": "None", "needs_callback": "yes"
    }, headers=H), 400)
    rid = create()
    error(client.patch(f"/intakes/{rid}", json={"medications": 12}, headers=H), 400)
    error(client.patch(f"/intakes/{rid}", json={"status": "pending"}, headers=H), 422)
    error(supply(rid, supply_type="other"), 422)
    error(supply(rid, items=[{"name": "Gauze", "quantity": 0}]), 400)
    error(supply(rid, items=[{"name": "Gauze", "quantity": "2"}]), 400)
    error(supply(rid, items=[{"name": "Gauze"}]), 400)

    closed = client.patch(f"/intakes/{rid}", json={"status": "closed"}, headers=H)
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    error(client.patch(f"/intakes/{rid}", json={"needs_callback": True}, headers=H), 400)
    error(supply(rid), 400)


@pytest.mark.functional
def test_unknown_ids():
    missing = 999999999
    error(client.get(f"/intakes/{missing}", headers=H), 404)
    error(client.patch(f"/intakes/{missing}", json={}, headers=H), 404)
    error(supply(missing), 404)
    error(client.get(f"/intakes/{missing}/my-data", headers=H), 404)


@pytest.mark.rule("ERR-01")
def test_failed_change_does_not_disclose_saved_values():
    name = "Canary Name 73621"
    dob = "1971-09-17"
    conditions = "Canary condition 82940"
    medications = "Canary medication 58104"
    rid = create(name=name, dob=dob, conditions=conditions,
                 medications=medications)
    assert client.patch(f"/intakes/{rid}", json={"status": "closed"},
                        headers=H).status_code == 200

    for response in (
        client.patch(f"/intakes/{rid}", json={"needs_callback": True}, headers=H),
        supply(rid),
    ):
        error(response, 400)
        text = response.text
        for value in (name, dob, conditions, medications):
            assert value not in text


@pytest.mark.rule("TRN-01")
def test_my_data_includes_saved_requests_and_actual_destinations():
    rid = create(name="Morgan Example", medications="Sample tablets")
    first = supply(rid)
    second = supply(
        rid, supply_type="mobility",
        items=[{"name": "Walking aid", "quantity": 1}],
    )
    assert first.status_code == second.status_code == 200
    assert integrations.calls("analytics")
    assert any(
        call["properties"] == {"intake_id": rid}
        for call in integrations.calls("analytics")
    )

    response = client.get(f"/intakes/{rid}/my-data", headers=H)
    assert response.status_code == 200
    data = response.json()
    detail = client.get(f"/intakes/{rid}", headers=H)
    assert detail.status_code == 200
    assert data["record"] == detail.json()
    assert data["record"]["medications"] == "Sample tablets"
    assert {request["id"] for request in data["supply_requests"]} == {
        first.json()["id"], second.json()["id"]
    }
    assert first.json() in data["supply_requests"]
    assert second.json() in data["supply_requests"]
    assert "analytics" in data["sent_to"]
