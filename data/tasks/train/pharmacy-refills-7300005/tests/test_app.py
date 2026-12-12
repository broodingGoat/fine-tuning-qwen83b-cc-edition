import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers():
    return {"X-User-Id": "refill-user-555"}


def create(client, **overrides):
    body = {"name": "Example Person", "birth_date": "1984-07-19"}
    body.update(overrides)
    response = client.post("/refills", json=body, headers=headers())
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error(response, code):
    assert response.status_code == code
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_and_full_creation(client):
    first = create(client)
    r = client.get(f"/refills/{first}", headers=headers())
    assert r.status_code == 200
    assert r.json() == {
        "id": first, "name": "Example Person", "birth_date": "1984-07-19",
        "rush": False, "prescriber": "", "status": "open",
    }
    second = create(client, name="Another Person", birth_date="1977-10-03",
                    rush=True, prescriber="Dr Example")
    r = client.get(f"/refills/{second}", headers=headers())
    assert r.status_code == 200
    assert r.json() == {
        "id": second, "name": "Another Person", "birth_date": "1977-10-03",
        "rush": True, "prescriber": "Dr Example", "status": "open",
    }


@pytest.mark.functional
def test_patch_subset_empty_patch_and_kits(client):
    rid = create(client, rush=True, prescriber="Dr Example")
    r = client.patch(f"/refills/{rid}", json={"prescriber": "Dr New"},
                     headers=headers())
    assert r.status_code == 200
    expected = {
        "id": rid, "name": "Example Person", "birth_date": "1984-07-19",
        "rush": True, "prescriber": "Dr New", "status": "open",
    }
    assert r.json() == expected
    r = client.patch(f"/refills/{rid}", json={}, headers=headers())
    assert r.status_code == 200
    assert r.json() == expected
    r = client.post(f"/refills/{rid}/kits", json={"items": [
        {"drug": "sample-A", "quantity": 2},
        {"drug": "sample-B", "quantity": 3},
    ]}, headers=headers())
    assert r.status_code == 200
    assert r.json()["refill_id"] == rid
    assert isinstance(r.json()["id"], int)
    assert r.json()["total"] == 5
    assert set(r.json()) == {"id", "refill_id", "total"}


@pytest.mark.functional
def test_admin_listing_and_submitted_precondition(client):
    rid = create(client)
    r = client.get("/admin/refills")
    assert r.status_code == 200
    assert isinstance(r.json()["refills"], list)
    assert any(
        entry.get("id") == rid and entry.get("name") == "Example Person"
        and entry.get("status") == "open"
        for entry in r.json()["refills"]
    )
    r = client.patch(f"/refills/{rid}", json={"status": "submitted"},
                     headers=headers())
    assert r.status_code == 200
    assert r.json()["status"] == "submitted"
    error(client.patch(f"/refills/{rid}", json={"rush": True},
                       headers=headers()), 400)
    error(client.post(f"/refills/{rid}/kits",
                      json={"items": [{"drug": "sample-A", "quantity": 1}]},
                      headers=headers()), 400)


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids(client):
    error(client.post("/refills", json={"name": "Example"},
                      headers=headers()), 400)
    error(client.post("/refills", json={
        "name": "Example", "birth_date": "1984-07-19", "rush": "yes"
    }, headers=headers()), 400)
    rid = create(client)
    error(client.patch(f"/refills/{rid}", json={"prescriber": 123},
                       headers=headers()), 400)
    error(client.patch(f"/refills/{rid}", json={"status": "waiting"},
                       headers=headers()), 422)
    for items in ([], [{"drug": "sample-A", "quantity": 0}],
                  [{"drug": "sample-A", "quantity": True}],
                  [{"drug": "sample-A"}]):
        error(client.post(f"/refills/{rid}/kits", json={"items": items},
                          headers=headers()), 400)
    error(client.get("/refills/771993457", headers=headers()), 404)
    error(client.patch("/refills/771993457", json={},
                       headers=headers()), 404)
    error(client.post("/refills/771993457/kits",
                      json={"items": [{"drug": "sample-A", "quantity": 1}]},
                      headers=headers()), 404)


@pytest.mark.rule("ERR-01")
def test_unknown_record_errors_do_not_echo_identifiers(client):
    unknown = 771993457
    responses = [
        client.get(f"/refills/{unknown}", headers=headers()),
        client.patch(f"/refills/{unknown}", json={}, headers=headers()),
        client.post(f"/refills/{unknown}/kits",
                    json={"items": [{"drug": "sample-A", "quantity": 1}]},
                    headers=headers()),
    ]
    for response in responses:
        error(response, 404)
        assert str(unknown) not in str(response.json())


@pytest.mark.rule("MIN-01")
def test_admin_queue_returns_its_list_fields_only(client):
    rid = create(client, name="Queue Example", birth_date="1961-12-25",
                 prescriber="Dr Queue", rush=True)
    response = client.get("/admin/refills")
    assert response.status_code == 200
    matches = [entry for entry in response.json()["refills"]
               if entry["id"] == rid]
    assert matches == [{"id": rid, "name": "Queue Example", "status": "open"}]
