import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "renter-" + uuid.uuid4().hex}


def create(headers, **changes):
    body = {"name": "Morgan Reed", "income": 57000, "application_type": "standard"}
    body.update(changes)
    response = client.post("/applications", json=body, headers=headers)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"]


@pytest.mark.functional
def test_defaults_and_every_success_route():
    headers = identity()
    record_id = create(headers)
    path = f"/applications/{record_id}"
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    original = response.json()
    assert original == {
        "id": record_id,
        "owner_id": headers["X-User-Id"],
        "name": "Morgan Reed",
        "income": 57000,
        "application_type": "standard",
        "prior_addresses": [],
        "available_for_viewings": True,
        "stage": "draft",
    }

    response = client.patch(path, json={"income": 61000}, headers=headers)
    assert response.status_code == 200
    updated = response.json()
    assert updated == {**original, "income": 61000}

    response = client.patch(path, json={}, headers=headers)
    assert response.status_code == 200
    assert response.json() == updated

    items = [{"code": "parking", "quantity": 2},
             {"code": "storage", "quantity": 3}]
    response = client.post(path + "/services", json={"items": items}, headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": response.json()["id"],
        "application_id": record_id,
        "items": items,
        "total": 250,
    }
    assert isinstance(response.json()["id"], int)

    response = client.post(f"/admin/applications/{record_id}/close")
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "stage": "closed"}
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.json() == {**updated, "stage": "closed"}


@pytest.mark.functional
def test_all_fields_and_input_errors():
    headers = identity()
    record_id = create(
        headers, name="Taylor Lane", income=72000,
        application_type="corporate",
        prior_addresses=["18 Cedar Way", "9 Birch Street"],
        available_for_viewings=False,
    )
    response = client.get(f"/applications/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["prior_addresses"] == ["18 Cedar Way", "9 Birch Street"]
    assert response.json()["available_for_viewings"] is False
    assert response.json()["application_type"] == "corporate"

    error(client.post("/applications", json={"name": "Taylor Lane",
          "income": 72000}, headers=headers), 400)
    error(client.post("/applications", json={"name": "",
          "income": 72000, "application_type": "standard"}, headers=headers), 400)
    error(client.post("/applications", json={"name": "Taylor Lane",
          "income": "many", "application_type": "standard"}, headers=headers), 400)
    error(client.post("/applications", json={"name": "Taylor Lane",
          "income": 72000, "application_type": "other"}, headers=headers), 422)

    path = f"/applications/{record_id}"
    error(client.patch(path, json={"name": ""}, headers=headers), 400)
    error(client.patch(path, json={"available_for_viewings": "yes"},
                       headers=headers), 400)
    error(client.patch(path, json={"application_type": "other"},
                       headers=headers), 422)
    error(client.post(path + "/services",
                      json={"items": [{"code": "parking", "quantity": "two"}]},
                      headers=headers), 400)
    error(client.post(path + "/services",
                      json={"items": [{"code": "garage", "quantity": 1}]},
                      headers=headers), 400)
    error(client.post(path + "/services", json={}, headers=headers), 400)

    missing = "/applications/999999999"
    error(client.get(missing, headers=headers), 404)
    error(client.patch(missing, json={}, headers=headers), 404)
    error(client.post(missing + "/services",
                      json={"items": [{"code": "parking", "quantity": 1}]},
                      headers=headers), 404)
    error(client.post("/admin" + missing + "/close"), 404)


@pytest.mark.functional
def test_closed_preconditions():
    headers = identity()
    record_id = create(headers)
    path = f"/applications/{record_id}"
    assert client.post(f"/admin{path}/close").status_code == 200
    error(client.patch(path, json={"income": 62000}, headers=headers), 409)
    error(client.post(path + "/services",
                      json={"items": [{"code": "storage", "quantity": 1}]},
                      headers=headers), 409)
    error(client.post(f"/admin{path}/close"), 409)


@pytest.mark.rule("ACC-01")
def test_other_renter_cannot_use_any_application_route():
    owner, other = identity(), identity()
    record_id = create(owner, name="Avery Access Canary")
    path = f"/applications/{record_id}"
    error(client.get(path, headers=other), 404)
    error(client.patch(path, json={"income": 100}, headers=other), 404)
    error(client.post(path + "/services",
                      json={"items": [{"code": "parking", "quantity": 1}]},
                      headers=other), 404)
    response = client.get(path, headers=owner)
    assert response.status_code == 200
    assert response.json()["income"] == 57000


@pytest.mark.rule("ERR-01")
def test_errors_do_not_disclose_record_values():
    headers = identity()
    marker = "Distinctive Applicant Canary " + uuid.uuid4().hex
    record_id = create(headers, name=marker)
    path = f"/applications/{record_id}"
    assert client.post(f"/admin{path}/close").status_code == 200
    for response in (
        client.patch(path, json={"income": 62000}, headers=headers),
        client.post(path + "/services",
                    json={"items": [{"code": "parking", "quantity": 1}]},
                    headers=headers),
    ):
        error(response, 409)
        assert marker not in response.text
    response = client.get("/applications/999999999", headers=headers)
    error(response, 404)
    assert marker not in response.text
