import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app)


def new_bed(client):
    code = "bed-" + uuid.uuid4().hex
    response = client.post("/beds", json={"bed_code": code})
    assert response.status_code == 200
    return response.json()["id"], code


@pytest.mark.functional
def test_create_and_list_bed(client):
    bed_id, code = new_bed(client)
    assert type(bed_id) is int and bed_id > 0
    response = client.get("/beds")
    assert response.status_code == 200
    beds = response.json()["beds"]
    assert beds == sorted(beds, key=lambda bed: bed["id"])
    assert {"id": bed_id, "bed_code": code} in beds


@pytest.mark.functional
def test_duplicate_codes_are_exact_matches(client):
    _, code = new_bed(client)
    response = client.post("/beds", json={"bed_code": code})
    assert response.status_code == 409
    assert response.json() == {"error": "bed_code already exists"}
    different_case = client.post("/beds", json={"bed_code": code.upper()})
    assert different_case.status_code == 200


@pytest.mark.functional
def test_empty_and_whitespace_bed_codes(client):
    for code in ("", " \t "):
        response = client.post("/beds", json={"bed_code": code})
        assert response.status_code == 422
        assert response.json() == {"error": "invalid bed_code"}


@pytest.mark.functional
def test_bad_bed_bodies(client):
    for body in ({}, {"bed_code": 12}, []):
        response = client.post("/beds", json=body)
        assert response.status_code == 400
        assert response.json() == {"error": "invalid input"}
    malformed = client.post(
        "/beds", content="{", headers={"content-type": "application/json"}
    )
    assert malformed.status_code == 400
    assert malformed.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_empty_schedule_and_new_watering(client):
    bed_id, _ = new_bed(client)
    path = f"/beds/{bed_id}/waterings"
    empty = client.get(path)
    assert empty.status_code == 200
    assert empty.json() == {"waterings": []}

    created = client.post(path, json={"day": "monday", "liters": 8})
    assert created.status_code == 200
    watering_id = created.json()["id"]
    assert type(watering_id) is int and watering_id > 0
    assert client.get(path).json() == {
        "waterings": [{"id": watering_id, "day": "monday", "liters": 8}]
    }


@pytest.mark.functional
def test_liter_boundaries_and_id_order(client):
    bed_id, _ = new_bed(client)
    path = f"/beds/{bed_id}/waterings"
    first = client.post(path, json={"day": "sunday", "liters": 50})
    second = client.post(path, json={"day": "monday", "liters": 1})
    assert first.status_code == second.status_code == 200
    first_id, second_id = first.json()["id"], second.json()["id"]
    assert first_id < second_id
    assert client.get(path).json() == {
        "waterings": [
            {"id": first_id, "day": "sunday", "liters": 50},
            {"id": second_id, "day": "monday", "liters": 1},
        ]
    }


@pytest.mark.functional
def test_duplicate_day_is_per_bed(client):
    bed_id, _ = new_bed(client)
    other_id, _ = new_bed(client)
    path = f"/beds/{bed_id}/waterings"
    assert client.post(path, json={"day": "friday", "liters": 2}).status_code == 200
    duplicate = client.post(path, json={"day": "friday", "liters": 3})
    assert duplicate.status_code == 409
    assert duplicate.json() == {"error": "day already scheduled"}
    assert client.post(
        f"/beds/{other_id}/waterings", json={"day": "friday", "liters": 3}
    ).status_code == 200
    assert len(client.get(path).json()["waterings"]) == 1


@pytest.mark.functional
def test_invalid_day_and_liters(client):
    bed_id, _ = new_bed(client)
    path = f"/beds/{bed_id}/waterings"
    for day in ("Monday", "holiday"):
        response = client.post(path, json={"day": day, "liters": 5})
        assert response.status_code == 422
        assert response.json() == {"error": "invalid day"}
    for liters in (0, 51, -1):
        response = client.post(path, json={"day": "tuesday", "liters": liters})
        assert response.status_code == 422
        assert response.json() == {"error": "invalid liters"}


@pytest.mark.functional
def test_missing_and_ill_typed_watering_fields(client):
    bed_id, _ = new_bed(client)
    path = f"/beds/{bed_id}/waterings"
    for body in (
        {},
        {"day": "monday"},
        {"liters": 2},
        {"day": 4, "liters": 2},
        {"day": "monday", "liters": 2.5},
        {"day": "monday", "liters": True},
        [],
    ):
        response = client.post(path, json=body)
        assert response.status_code == 400
        assert response.json() == {"error": "invalid input"}
    assert client.get(path).json() == {"waterings": []}


@pytest.mark.functional
def test_unknown_ids_and_wrong_bed(client):
    bed_id, _ = new_bed(client)
    other_id, _ = new_bed(client)
    created = client.post(
        f"/beds/{bed_id}/waterings", json={"day": "wednesday", "liters": 4}
    )
    watering_id = created.json()["id"]
    unknown_bed = max(bed_id, other_id) + 1000000

    for response in (
        client.get(f"/beds/{unknown_bed}/waterings"),
        client.post(
            f"/beds/{unknown_bed}/waterings",
            json={"day": "monday", "liters": 3},
        ),
        client.delete(f"/beds/{unknown_bed}/waterings/{watering_id}"),
        client.delete(f"/beds/{other_id}/waterings/{watering_id}"),
    ):
        assert response.status_code == 404
        assert response.json() == {"error": "not found"}


@pytest.mark.functional
def test_delete_frees_day_and_cannot_be_repeated(client):
    bed_id, _ = new_bed(client)
    path = f"/beds/{bed_id}/waterings"
    watering_id = client.post(
        path, json={"day": "thursday", "liters": 7}
    ).json()["id"]
    deleted = client.delete(f"{path}/{watering_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(path).json() == {"waterings": []}

    again = client.delete(f"{path}/{watering_id}")
    assert again.status_code == 404
    assert again.json() == {"error": "not found"}
    replacement = client.post(path, json={"day": "thursday", "liters": 9})
    assert replacement.status_code == 200
    assert replacement.json()["id"] > watering_id
