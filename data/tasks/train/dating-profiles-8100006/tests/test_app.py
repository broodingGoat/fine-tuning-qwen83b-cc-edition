import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "dating-test-" + uuid.uuid4().hex}


def details(tag=None):
    tag = tag or uuid.uuid4().hex
    return {
        "name": "Example " + tag,
        "age": 29,
        "location": "Sample City " + tag,
        "orientation": "bi",
        "email": tag + "@example.test",
        "phone": "202-555-0142",
        "bio": "Loves long walks " + tag,
    }


def create(headers, data=None):
    return client.post("/profiles", headers=headers, json=data or details())


@pytest.mark.functional
def test_route_successes_and_account_closure():
    headers = identity()
    record = details()
    made = create(headers, record)
    assert made.status_code == 200
    profile_id = made.json()["id"]
    assert isinstance(profile_id, int)

    own = client.get("/me", headers=headers)
    assert own.status_code == 200
    assert own.json()["id"] == profile_id
    assert own.json()["name"] == record["name"]
    assert own.json()["age"] == record["age"]
    assert own.json()["location"] == record["location"]
    assert own.json()["orientation"] == record["orientation"]
    assert own.json()["visit_count"] == 0

    visited = client.post("/me/visit", headers=headers)
    assert visited.status_code == 200
    assert visited.json() == {"visit_count": 1}

    mailing = client.get("/admin/mailing-list")
    assert mailing.status_code == 200
    assert {
        "id": profile_id, "name": record["name"], "email": record["email"]
    } in mailing.json()["entries"]

    expected_search = {
        "id": profile_id,
        "name": record["name"],
        "location": record["location"],
        "orientation": record["orientation"],
    }
    search = client.get("/search")
    assert search.status_code == 200
    assert expected_search in search.json()["entries"]

    exported = client.get("/admin/search-export")
    assert exported.status_code == 200
    assert expected_search in exported.json()["entries"]

    before = client.get("/admin/visit-counts")
    assert before.status_code == 200
    previous_count = before.json()["closed_visit_count"]

    closed = client.post("/me/close-account", headers=headers)
    assert closed.status_code == 204
    assert closed.content == b""
    assert client.get("/me", headers=headers).status_code == 404
    after = client.get("/admin/visit-counts")
    assert after.status_code == 200
    assert after.json() == {"closed_visit_count": previous_count + 1}


@pytest.mark.functional
def test_errors_and_validation():
    missing_user = identity()
    response = client.get("/me", headers=missing_user)
    assert response.status_code == 404
    assert set(response.json()) == {"error"}

    for path in ("/me/visit", "/me/close-account"):
        response = client.post(path, headers=missing_user)
        assert response.status_code == 404
        assert set(response.json()) == {"error"}

    headers = identity()
    base = details()
    for invalid in (
        {k: v for k, v in base.items() if k != "email"},
        {**base, "age": "twenty-nine"},
        {**base, "phone": 123},
    ):
        response = create(headers, invalid)
        assert response.status_code == 422
        assert set(response.json()) == {"error"}

    invalid_choice = create(headers, {**base, "orientation": "sideways"})
    assert invalid_choice.status_code == 422
    assert invalid_choice.json() == {"error": "invalid orientation"}

    assert create(headers, base).status_code == 200
    duplicate = create(headers, details())
    assert duplicate.status_code == 409
    assert set(duplicate.json()) == {"error"}


@pytest.mark.rule("DEL-01")
def test_closure_clears_all_read_surfaces_and_re_registration_starts_fresh():
    old_user = identity()
    other_user = identity()
    unique = uuid.uuid4().hex
    old_data = details("canary-" + unique)
    old_data["phone"] = "202-555-0198"
    old_data["bio"] = "Private hiking story " + unique
    other_data = details("other-" + unique)

    old_id = create(old_user, old_data).json()["id"]
    other_id = create(other_user, other_data).json()["id"]
    assert client.post("/me/visit", headers=old_user).json() == {"visit_count": 1}
    assert client.post("/me/visit", headers=old_user).json() == {"visit_count": 2}
    before = client.get("/admin/visit-counts").json()["closed_visit_count"]

    response = client.post("/me/close-account", headers=old_user)
    assert response.status_code == 204
    assert response.content == b""

    own = client.get("/me", headers=old_user)
    assert own.status_code == 404
    assert unique not in own.text

    other = client.get("/me", headers=other_user)
    assert other.status_code == 200
    assert other.json()["id"] == other_id
    assert other.json()["name"] == other_data["name"]

    surfaces = (
        client.get("/admin/mailing-list"),
        client.get("/search"),
        client.get("/admin/search-export"),
        client.get("/admin/visit-counts"),
    )
    for surface in surfaces:
        assert surface.status_code == 200
        assert old_data["name"] not in surface.text
        assert old_data["email"] not in surface.text
        assert old_data["phone"] not in surface.text
        assert old_data["bio"] not in surface.text
        assert old_data["location"] not in surface.text

    assert client.get("/admin/visit-counts").json() == {
        "closed_visit_count": before + 2
    }
    for route in ("/admin/mailing-list", "/search", "/admin/search-export"):
        entries = client.get(route).json()["entries"]
        assert all(entry["id"] != old_id for entry in entries)
        assert any(entry["id"] == other_id for entry in entries)

    new_response = create(old_user, old_data)
    assert new_response.status_code == 200
    new_id = new_response.json()["id"]
    assert new_id != old_id
    fresh = client.get("/me", headers=old_user)
    assert fresh.status_code == 200
    assert fresh.json()["visit_count"] == 0
    for route in ("/admin/mailing-list", "/search", "/admin/search-export"):
        entries = client.get(route).json()["entries"]
        assert all(entry["id"] != old_id for entry in entries)
        assert len([entry for entry in entries if entry["id"] == new_id]) == 1


@pytest.mark.rule("MIN-01")
def test_each_read_surface_has_just_its_requested_fields():
    headers = identity()
    info = details()
    profile_id = create(headers, info).json()["id"]

    own = client.get("/me", headers=headers)
    assert own.status_code == 200
    assert set(own.json()) == {
        "id", "name", "age", "location", "orientation", "visit_count"
    }

    mailing = client.get("/admin/mailing-list")
    entry = next(e for e in mailing.json()["entries"] if e["id"] == profile_id)
    assert set(entry) == {"id", "name", "email"}

    for route in ("/search", "/admin/search-export"):
        response = client.get(route)
        assert response.status_code == 200
        entry = next(e for e in response.json()["entries"] if e["id"] == profile_id)
        assert set(entry) == {"id", "name", "location", "orientation"}

    assert set(client.get("/admin/visit-counts").json()) == {
        "closed_visit_count"
    }
