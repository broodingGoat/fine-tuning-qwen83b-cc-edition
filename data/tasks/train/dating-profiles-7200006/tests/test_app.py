import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user="profile-owner"):
    return {"X-User-Id": user}


def create(**fields):
    body = {"name": "Mara Example", "age": 29}
    body.update(fields)
    response = client.post("/profiles", json=body, headers=headers())
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)


@pytest.mark.functional
def test_defaults_detail_card_and_addons():
    profile_id = create()
    detail = client.get(f"/profiles/{profile_id}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == {
        "id": profile_id,
        "name": "Mara Example",
        "age": 29,
        "locations": [],
        "visible": True,
        "location": "",
        "orientation": "undisclosed",
    }

    card = client.get(f"/profiles/{profile_id}/card", headers=headers())
    assert card.status_code == 200
    assert card.json()["name"] == "Mara Example"
    assert card.json()["location"] == ""

    added = client.post(
        f"/profiles/{profile_id}/addons",
        json={"items": [
            {"code": "boost", "quantity": 2},
            {"code": "spotlight", "quantity": 1},
        ]},
        headers=headers(),
    )
    assert added.status_code == 200
    assert set(added.json()) == {"id", "profile_id", "total"}
    assert added.json()["profile_id"] == profile_id
    assert added.json()["total"] == 26


@pytest.mark.functional
def test_all_create_fields_and_partial_updates():
    profile_id = create(locations=["Portland"], visible=True)
    path = f"/profiles/{profile_id}"
    first = client.put(path, json={"orientation": "bisexual"}, headers=headers())
    assert first.status_code == 200
    assert first.json() == {
        "id": profile_id,
        "name": "Mara Example",
        "age": 29,
        "locations": ["Portland"],
        "visible": True,
        "location": "",
        "orientation": "bisexual",
    }
    unchanged = client.put(path, json={}, headers=headers())
    assert unchanged.status_code == 200
    assert unchanged.json() == first.json()
    moved = client.put(path, json={"location": "Portland"}, headers=headers())
    assert moved.status_code == 200
    assert moved.json()["location"] == "Portland"


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    error_shape(client.post("/profiles", json={"name": "Mara"}, headers=headers()), 400)
    error_shape(
        client.post(
            "/profiles",
            json={"name": "Mara", "age": 29, "visible": "true"},
            headers=headers(),
        ),
        400,
    )
    error_shape(
        client.post("/profiles", json={"name": "Mara", "age": "29"}, headers=headers()),
        400,
    )
    error_shape(
        client.post("/profiles", json={"name": "Mara", "age": 17}, headers=headers()),
        400,
    )

    profile_id = create()
    path = f"/profiles/{profile_id}"
    error_shape(client.put(path, json={"visible": "false"}, headers=headers()), 400)
    error_shape(client.put(path, json={"orientation": "other"}, headers=headers()), 422)
    error_shape(
        client.post(f"{path}/addons", json={"items": []}, headers=headers()), 400
    )
    error_shape(
        client.post(
            f"{path}/addons",
            json={"items": [{"code": "boost", "quantity": "2"}]},
            headers=headers(),
        ),
        400,
    )
    error_shape(
        client.post(
            f"{path}/addons",
            json={"items": [{"code": "unknown", "quantity": 1}]},
            headers=headers(),
        ),
        422,
    )

    assert client.put(path, json={"visible": False}, headers=headers()).status_code == 200
    error_shape(
        client.post(
            f"{path}/addons",
            json={"items": [{"code": "boost", "quantity": 1}]},
            headers=headers(),
        ),
        409,
    )

    for method, url, body in [
        ("get", "/profiles/99999999", None),
        ("put", "/profiles/99999999", {}),
        ("get", "/profiles/99999999/card", None),
        ("post", "/profiles/99999999/addons", {"items": [{"code": "boost", "quantity": 1}]}),
    ]:
        kwargs = {"headers": headers()}
        if body is not None:
            kwargs["json"] = body
        error_shape(getattr(client, method)(url, **kwargs), 404)


@pytest.mark.rule("ERR-01")
def test_failed_precondition_does_not_expose_saved_profile():
    marker = "Distinctive Cedar Name"
    profile_id = create(name=marker, locations=["Canary Grove"])
    path = f"/profiles/{profile_id}"
    assert client.put(path, json={"visible": False}, headers=headers()).status_code == 200
    response = client.post(
        f"{path}/addons",
        json={"items": [{"code": "boost", "quantity": 1}]},
        headers=headers(),
    )
    error_shape(response, 409)
    text = response.text
    assert marker not in text
    assert "Canary Grove" not in text
    assert "Traceback" not in text


@pytest.mark.rule("MIN-01")
def test_browse_card_contains_only_card_fields():
    profile_id = create(name="Nina Example", age=43, locations=["Secret Cove"])
    path = f"/profiles/{profile_id}"
    assert client.put(
        path,
        json={"location": "Austin", "orientation": "bisexual"},
        headers=headers(),
    ).status_code == 200
    response = client.get(f"{path}/card", headers=headers())
    assert response.status_code == 200
    assert response.json() == {"name": "Nina Example", "location": "Austin"}
    assert "Secret Cove" not in response.text
