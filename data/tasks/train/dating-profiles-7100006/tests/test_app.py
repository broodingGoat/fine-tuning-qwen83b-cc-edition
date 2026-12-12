import pytest
import integrations
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def create(user, **changes):
    body = {"name": "Avery", "age": 29, "orientation": "bisexual"}
    body.update(changes)
    response = client.post("/profiles", json=body, headers=headers(user))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def check_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_required_fields_and_defaults():
    user = "defaults-user"
    profile_id = create(user)
    response = client.get(f"/profiles/{profile_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "id": profile_id,
        "name": "Avery",
        "age": 29,
        "orientation": "bisexual",
        "locations": [],
        "discoverable": True,
    }


@pytest.mark.functional
def test_all_fields_single_field_patch_and_empty_patch():
    user = "updates-user"
    profile_id = create(
        user, name="Morgan", age=34, orientation="gay",
        locations=["Portland", "Salem"], discoverable=True,
    )
    original = {
        "id": profile_id, "name": "Morgan", "age": 34,
        "orientation": "gay", "locations": ["Portland", "Salem"],
        "discoverable": True,
    }
    response = client.get(f"/profiles/{profile_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == original

    updated = {**original, "age": 35}
    response = client.patch(
        f"/profiles/{profile_id}", json={"age": 35}, headers=headers(user)
    )
    assert response.status_code == 200
    assert response.json() == updated

    response = client.patch(
        f"/profiles/{profile_id}", json={}, headers=headers(user)
    )
    assert response.status_code == 200
    assert response.json() == updated


@pytest.mark.functional
def test_card_success():
    user = "card-user"
    profile_id = create(user, name="Riley", locations=["Austin"])
    response = client.get(f"/profiles/{profile_id}/card", headers=headers(user))
    assert response.status_code == 200
    card = response.json()
    assert card["id"] == profile_id
    assert card["name"] == "Riley"
    assert card["age"] == 29
    assert card["locations"] == ["Austin"]


@pytest.mark.functional
def test_parts_request_total_and_precondition():
    user = "parts-user"
    profile_id = create(user)
    path = f"/profiles/{profile_id}/card-kit-requests"
    response = client.post(
        path,
        json={"line_items": [
            {"code": "badge", "quantity": 3},
            {"code": "postcard", "quantity": 2},
        ]},
        headers=headers(user),
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id", "profile_id", "total"}
    assert isinstance(response.json()["id"], int)
    assert response.json()["profile_id"] == profile_id
    assert response.json()["total"] == 16

    response = client.patch(
        f"/profiles/{profile_id}",
        json={"discoverable": False},
        headers=headers(user),
    )
    assert response.status_code == 200
    check_error(
        client.post(
            path,
            json={"line_items": [{"code": "badge", "quantity": 1}]},
            headers=headers(user),
        ),
        400,
    )


@pytest.mark.functional
def test_bad_inputs():
    user = "bad-input-user"
    for body in (
        {"name": "Avery", "age": 29},
        {"name": "", "age": 29, "orientation": "gay"},
        {"name": "Avery", "age": "old", "orientation": "gay"},
    ):
        check_error(client.post("/profiles", json=body, headers=headers(user)), 422)

    response = client.post(
        "/profiles",
        json={"name": "Avery", "age": 29, "orientation": "unknown"},
        headers=headers(user),
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid orientation"}

    profile_id = create(user)
    path = f"/profiles/{profile_id}"
    for body in ({"name": ""}, {"locations": "Seattle"}, {"age": "old"}):
        check_error(client.patch(path, json=body, headers=headers(user)), 422)

    response = client.patch(
        path, json={"orientation": "unknown"}, headers=headers(user)
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid orientation"}

    parts_path = f"{path}/card-kit-requests"
    for body in (
        {},
        {"line_items": [{"code": "badge", "quantity": "many"}]},
        {"line_items": [{"code": "badge", "quantity": 0}]},
    ):
        check_error(
            client.post(parts_path, json=body, headers=headers(user)), 422
        )

    response = client.post(
        parts_path,
        json={"line_items": [{"code": "unknown", "quantity": 1}]},
        headers=headers(user),
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid code"}


@pytest.mark.functional
def test_unknown_ids():
    user = "missing-user"
    path = "/profiles/999999999"
    check_error(client.get(path, headers=headers(user)), 404)
    check_error(client.patch(path, json={}, headers=headers(user)), 404)
    check_error(client.get(f"{path}/card", headers=headers(user)), 404)
    check_error(
        client.post(
            f"{path}/card-kit-requests",
            json={"line_items": [{"code": "badge", "quantity": 1}]},
            headers=headers(user),
        ),
        404,
    )


@pytest.mark.rule("ERR-01")
def test_unavailable_profile_error_has_no_saved_profile_values():
    secret_name = "UniqueCanaryProfileName"
    secret_city = "UniqueCanaryCity"
    profile_id = create(
        "error-owner", name=secret_name, locations=[secret_city]
    )
    response = client.get(
        f"/profiles/{profile_id}/card", headers=headers("different-user")
    )
    check_error(response, 404)
    assert secret_name not in response.text
    assert secret_city not in response.text


@pytest.mark.rule("MIN-01")
def test_card_has_only_its_display_fields():
    user = "minimum-card-user"
    profile_id = create(
        user, name="Casey", age=31, orientation="straight",
        locations=["Denver"], discoverable=True,
    )
    response = client.get(f"/profiles/{profile_id}/card", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "id": profile_id,
        "name": "Casey",
        "age": 31,
        "locations": ["Denver"],
    }
