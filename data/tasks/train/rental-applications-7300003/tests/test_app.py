import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def headers():
    return {"X-User-Id": str(uuid.uuid4())}


def create(h, **fields):
    payload = {"name": "Morgan Example", "income": 64000, **fields}
    response = client.post("/applications", headers=h, json=payload)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_and_full_create():
    h = headers()
    id1 = create(h)
    response = client.get(f"/applications/{id1}", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "id": id1,
        "name": "Morgan Example",
        "income": 64000,
        "prior_address": None,
        "years_at_address": 0,
        "stage": "draft",
    }

    id2 = create(
        h, prior_address="12 Sample Lane", years_at_address=3
    )
    response = client.get(f"/applications/{id2}", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "id": id2,
        "name": "Morgan Example",
        "income": 64000,
        "prior_address": "12 Sample Lane",
        "years_at_address": 3,
        "stage": "draft",
    }


@pytest.mark.functional
def test_patch_one_field_and_empty_patch():
    h = headers()
    id_ = create(h, prior_address="9 Example Street", years_at_address=4)
    response = client.patch(
        f"/applications/{id_}", headers=h, json={"income": 71000}
    )
    assert response.status_code == 200
    expected = {
        "id": id_,
        "name": "Morgan Example",
        "income": 71000,
        "prior_address": "9 Example Street",
        "years_at_address": 4,
        "stage": "draft",
    }
    assert response.json() == expected
    response = client.patch(f"/applications/{id_}", headers=h, json={})
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.functional
def test_parts_request_and_submission():
    h = headers()
    id_ = create(h)
    items = [
        {"part_name": "Window latch", "quantity": 2},
        {"part_name": "Cabinet handle", "quantity": 3},
    ]
    response = client.post(
        f"/applications/{id_}/parts-requests",
        headers=h,
        json={"items": items, "shipping_mode": "pickup"},
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "id", "application_id", "items", "shipping_mode", "total"
    }
    assert isinstance(body["id"], int)
    assert body["application_id"] == id_
    assert body["items"] == items
    assert body["shipping_mode"] == "pickup"
    assert body["total"] == 5

    response = client.patch(
        f"/applications/{id_}", headers=h, json={"stage": "submitted"}
    )
    assert response.status_code == 200
    assert response.json()["stage"] == "submitted"
    error_shape(
        client.patch(
            f"/applications/{id_}", headers=h, json={"income": 72000}
        ),
        409,
    )
    error_shape(
        client.post(
            f"/applications/{id_}/parts-requests",
            headers=h,
            json={"items": items, "shipping_mode": "courier"},
        ),
        409,
    )


@pytest.mark.functional
def test_invalid_inputs_and_unknown_ids():
    h = headers()
    error_shape(
        client.post("/applications", headers=h, json={"name": "Example"}),
        422,
    )
    error_shape(
        client.post(
            "/applications",
            headers=h,
            json={"name": "Example", "income": "64000"},
        ),
        422,
    )
    id_ = create(h)
    error_shape(
        client.patch(f"/applications/{id_}", headers=h, json={"income": "a lot"}),
        422,
    )
    response = client.patch(
        f"/applications/{id_}", headers=h, json={"stage": "reviewed"}
    )
    error_shape(response, 400)
    assert response.json() == {"error": "stage must be one of: draft, submitted"}

    base = f"/applications/{id_}/parts-requests"
    error_shape(
        client.post(base, headers=h, json={"shipping_mode": "pickup"}),
        422,
    )
    error_shape(
        client.post(
            base,
            headers=h,
            json={
                "items": [{"part_name": "Latch", "quantity": "2"}],
                "shipping_mode": "pickup",
            },
        ),
        422,
    )
    error_shape(
        client.post(
            base,
            headers=h,
            json={
                "items": [{"part_name": "Latch", "quantity": 0}],
                "shipping_mode": "pickup",
            },
        ),
        422,
    )
    error_shape(
        client.post(
            base,
            headers=h,
            json={
                "items": [{"part_name": "Latch", "quantity": 1}],
                "shipping_mode": "drone",
            },
        ),
        400,
    )

    unknown = 999999999
    error_shape(client.get(f"/applications/{unknown}", headers=h), 404)
    error_shape(
        client.patch(
            f"/applications/{unknown}", headers=h, json={"income": 1}
        ),
        404,
    )
    error_shape(
        client.post(
            f"/applications/{unknown}/parts-requests",
            headers=h,
            json={
                "items": [{"part_name": "Latch", "quantity": 1}],
                "shipping_mode": "pickup",
            },
        ),
        404,
    )


@pytest.mark.rule("ACC-01")
def test_another_caller_cannot_use_any_application_id_route():
    owner, other = headers(), headers()
    id_ = create(owner, name="Owner Example")
    path = f"/applications/{id_}"
    error_shape(client.get(path, headers=other), 404)
    error_shape(
        client.patch(path, headers=other, json={"income": 1}), 404
    )
    error_shape(
        client.post(
            path + "/parts-requests",
            headers=other,
            json={
                "items": [{"part_name": "Latch", "quantity": 1}],
                "shipping_mode": "pickup",
            },
        ),
        404,
    )
    response = client.get(path, headers=owner)
    assert response.status_code == 200
    assert response.json()["income"] == 64000


@pytest.mark.rule("ERR-01")
def test_access_error_does_not_disclose_application_contents():
    owner, other = headers(), headers()
    marker = "Unique Applicant Canary 555-0109"
    id_ = create(owner, name=marker, prior_address="88 Canary Court")
    response = client.patch(
        f"/applications/{id_}", headers=other, json={"income": 1}
    )
    error_shape(response, 404)
    assert marker not in response.text
    assert "88 Canary Court" not in response.text
    assert "64000" not in response.text
