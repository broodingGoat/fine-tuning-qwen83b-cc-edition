import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": f"renter-{uuid.uuid4().hex}"}


def details(tag=None):
    tag = tag or uuid.uuid4().hex
    return {
        "name": f"Renter {tag}",
        "email": f"{tag}@example.test",
        "income": 62000,
        "prior_addresses": [f"17 {tag} Lane"],
    }


def register(client, headers, info=None):
    info = info or details()
    response = client.post("/me", headers=headers, json=info)
    assert response.status_code == 201
    assert isinstance(response.json()["id"], int)
    return info


def make_application(client, headers, unit=None):
    unit = unit or f"Unit-{uuid.uuid4().hex}"
    response = client.post(
        "/applications",
        headers=headers,
        json={"unit_code": unit, "stage": "draft"},
    )
    assert response.status_code == 201
    return response.json()["id"], unit


@pytest.mark.functional
def test_account_and_application_routes(client):
    headers = identity()
    info = register(client, headers)
    account = client.get("/me", headers=headers)
    assert account.status_code == 200
    assert {k: account.json()[k] for k in info} == info

    application_id, unit = make_application(client, headers)
    expected = {
        "id": application_id,
        "unit_code": unit,
        "stage": "draft",
        "applicant_name": info["name"],
        "income": info["income"],
        "prior_addresses": info["prior_addresses"],
    }
    one = client.get(f"/applications/{application_id}", headers=headers)
    assert one.status_code == 200
    assert one.json() == expected

    listing = client.get("/applications", headers=headers)
    assert listing.status_code == 200
    assert expected in listing.json()["applications"]

    activity = client.get("/activity", headers=headers)
    assert activity.status_code == 200
    assert {
        "application_id": application_id,
        "event": "created",
        "applicant_name": info["name"],
        "income": info["income"],
        "prior_addresses": info["prior_addresses"],
    } in activity.json()["events"]

    overview_item = {
        "application_id": application_id,
        "unit_code": unit,
        "stage": "draft",
        "applicant_name": info["name"],
        "income": info["income"],
        "prior_addresses": info["prior_addresses"],
    }
    for path, kwargs in [
        ("/admin/overview", {}),
        ("/admin/search", {"params": {"name": info["name"].upper()}}),
        ("/admin/export", {}),
    ]:
        response = client.get(path, **kwargs)
        assert response.status_code == 200
        assert overview_item in response.json()["applications"]


@pytest.mark.functional
def test_errors_and_duplicate_unit(client):
    headers = identity()
    assert client.get("/me", headers=headers).status_code == 404
    assert client.get("/applications/999999999", headers=headers).status_code == 404

    for bad in [
        {"name": "Someone", "email": "x@example.test", "income": 1},
        {
            "name": "Someone",
            "email": "x@example.test",
            "income": "many",
            "prior_addresses": [],
        },
    ]:
        response = client.post("/me", headers=headers, json=bad)
        assert response.status_code == 400
        assert set(response.json()) == {"error"}

    register(client, headers)
    bad_type = client.post(
        "/applications", headers=headers, json={"unit_code": 123, "stage": "draft"}
    )
    assert bad_type.status_code == 400
    assert set(bad_type.json()) == {"error"}

    invalid = client.post(
        "/applications", headers=headers, json={"unit_code": "7A", "stage": "reviewed"}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid stage"}

    created = client.post(
        "/applications", headers=headers, json={"unit_code": "7A", "stage": "submitted"}
    )
    assert created.status_code == 201
    duplicate = client.post(
        "/applications", headers=headers, json={"unit_code": "7A", "stage": "draft"}
    )
    assert duplicate.status_code == 400
    assert set(duplicate.json()) == {"error"}
    search_error = client.get("/admin/search")
    assert search_error.status_code == 400
    assert set(search_error.json()) == {"error"}


@pytest.mark.functional
def test_delete_and_other_renter(client):
    first, second = identity(), identity()
    register(client, first)
    other_info = register(client, second)
    first_id, _ = make_application(client, first)
    other_id, _ = make_application(client, second)

    response = client.delete("/me", headers=first)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get("/me", headers=first).status_code == 404

    other = client.get(f"/applications/{other_id}", headers=second)
    assert other.status_code == 200
    assert other.json()["applicant_name"] == other_info["name"]
    assert other.json()["income"] == other_info["income"]
    assert other.json()["prior_addresses"] == other_info["prior_addresses"]
    assert client.get(f"/applications/{first_id}", headers=first).status_code == 404


@pytest.mark.rule("ACC-01")
def test_application_id_cannot_cross_renters(client):
    owner, visitor = identity(), identity()
    owner_info = register(client, owner)
    register(client, visitor)
    application_id, _ = make_application(client, owner)

    assert client.get(f"/applications/{application_id}", headers=owner).status_code == 200
    response = client.get(f"/applications/{application_id}", headers=visitor)
    assert response.status_code == 404
    assert set(response.json()) == {"error"}
    assert owner_info["name"] not in response.text


@pytest.mark.rule("DEL-01")
def test_closed_account_disappears_from_all_views_and_stays_gone(client):
    headers = identity()
    tag = f"canary-{uuid.uuid4().hex}"
    info = details(tag)
    register(client, headers, info)
    old_id, _ = make_application(client, headers)

    assert client.delete("/me", headers=headers).status_code == 204
    assert client.get("/me", headers=headers).status_code == 404
    assert client.get(f"/applications/{old_id}", headers=headers).status_code == 404

    for path, kwargs in [
        ("/admin/overview", {}),
        ("/admin/search", {"params": {"name": info["name"]}}),
        ("/admin/export", {}),
    ]:
        response = client.get(path, **kwargs)
        assert response.status_code == 200
        for value in (info["name"], info["email"], info["prior_addresses"][0]):
            assert value not in response.text
        assert old_id not in [row["application_id"] for row in response.json()["applications"]]

    register(client, headers, info)
    for path, field in [("/applications", "applications"), ("/activity", "events")]:
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        assert response.json()[field] == []

    new_id, _ = make_application(client, headers)
    assert new_id != old_id
    assert client.get(f"/applications/{old_id}", headers=headers).status_code == 404
    assert old_id not in [
        row["application_id"]
        for row in client.get("/admin/search", params={"name": info["name"]}).json()["applications"]
    ]
