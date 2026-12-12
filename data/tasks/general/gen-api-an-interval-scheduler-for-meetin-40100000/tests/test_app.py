import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


def code():
    return "room-" + uuid.uuid4().hex


def room(client, size="small"):
    response = client.post("/rooms", json={"code": code(), "size": size})
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_create_and_list_room():
    client = TestClient(app)
    label = code()
    response = client.post("/rooms", json={"code": f"  {label}  ", "size": "large"})
    assert response.status_code == 200
    room_id = response.json()["id"]
    assert isinstance(room_id, int)
    listing = client.get("/rooms")
    assert listing.status_code == 200
    rooms = listing.json()["rooms"]
    assert rooms == sorted(rooms, key=lambda item: item["id"])
    assert {"id": room_id, "code": label, "size": "large"} in rooms


@pytest.mark.functional
def test_duplicate_trimmed_code():
    client = TestClient(app)
    label = code()
    assert client.post("/rooms", json={"code": label, "size": "small"}).status_code == 200
    response = client.post("/rooms", json={"code": f" {label} ", "size": "large"})
    assert response.status_code == 409
    assert response.json() == {"error": "duplicate code"}


@pytest.mark.functional
def test_invalid_room_values():
    client = TestClient(app)
    for payload, status, error in [
        ({"code": "   ", "size": "small"}, 422, "invalid code"),
        ({"code": code(), "size": "medium"}, 422, "invalid size"),
        ({"code": code(), "size": 4}, 422, "invalid input"),
        ({"size": "small"}, 422, "invalid input"),
        ({}, 422, "invalid input"),
    ]:
        response = client.post("/rooms", json=payload)
        assert response.status_code == status
        assert response.json() == {"error": error}


@pytest.mark.functional
def test_create_and_list_reservations_sorted():
    client = TestClient(app)
    room_id = room(client)
    later = client.post(
        "/reservations", json={"room_id": room_id, "start": 600, "end": 700}
    )
    earlier = client.post(
        "/reservations", json={"room_id": room_id, "start": 100, "end": 200}
    )
    assert later.status_code == earlier.status_code == 200
    listing = client.get(f"/rooms/{room_id}/reservations")
    assert listing.status_code == 200
    assert listing.json() == {
        "reservations": [
            {"id": earlier.json()["id"], "room_id": room_id, "start": 100, "end": 200},
            {"id": later.json()["id"], "room_id": room_id, "start": 600, "end": 700},
        ]
    }


@pytest.mark.functional
def test_empty_reservations_and_boundary_minutes():
    client = TestClient(app)
    room_id = room(client)
    assert client.get(f"/rooms/{room_id}/reservations").json() == {"reservations": []}
    first = client.post(
        "/reservations", json={"room_id": room_id, "start": 0, "end": 720}
    )
    second = client.post(
        "/reservations", json={"room_id": room_id, "start": 720, "end": 1440}
    )
    assert first.status_code == second.status_code == 200


@pytest.mark.functional
def test_overlaps_including_duplicate_interval():
    client = TestClient(app)
    room_id = room(client)
    payload = {"room_id": room_id, "start": 100, "end": 200}
    assert client.post("/reservations", json=payload).status_code == 200
    for start, end in [(100, 200), (50, 101), (199, 250), (120, 130)]:
        response = client.post(
            "/reservations", json={"room_id": room_id, "start": start, "end": end}
        )
        assert response.status_code == 409
        assert response.json() == {"error": "overlap"}


@pytest.mark.functional
def test_same_interval_in_different_rooms():
    client = TestClient(app)
    first, second = room(client), room(client)
    for room_id in (first, second):
        response = client.post(
            "/reservations", json={"room_id": room_id, "start": 10, "end": 20}
        )
        assert response.status_code == 200


@pytest.mark.functional
def test_invalid_intervals():
    client = TestClient(app)
    room_id = room(client)
    for start, end in [(-1, 10), (10, 10), (20, 10), (0, 1441), (1440, 1440)]:
        response = client.post(
            "/reservations", json={"room_id": room_id, "start": start, "end": end}
        )
        assert response.status_code == 422
        assert response.json() == {"error": "invalid interval"}


@pytest.mark.functional
def test_missing_and_ill_typed_reservation_fields():
    client = TestClient(app)
    room_id = room(client)
    for payload in [
        {},
        {"room_id": room_id, "start": 0},
        {"room_id": room_id, "start": True, "end": 10},
        {"room_id": str(room_id), "start": 0, "end": 10},
        {"room_id": room_id, "start": 0.5, "end": 10},
    ]:
        response = client.post("/reservations", json=payload)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_unknown_ids():
    client = TestClient(app)
    unknown = 10**12
    response = client.post(
        "/reservations", json={"room_id": unknown, "start": 0, "end": 1}
    )
    assert response.status_code == 404
    assert response.json() == {"error": "not found"}
    for method, path in [
        (client.get, f"/rooms/{unknown}/reservations"),
        (client.delete, f"/reservations/{unknown}"),
    ]:
        response = method(path)
        assert response.status_code == 404
        assert response.json() == {"error": "not found"}


@pytest.mark.functional
def test_delete_frees_interval():
    client = TestClient(app)
    room_id = room(client)
    payload = {"room_id": room_id, "start": 300, "end": 400}
    created = client.post("/reservations", json=payload)
    reservation_id = created.json()["id"]
    deleted = client.delete(f"/reservations/{reservation_id}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"/rooms/{room_id}/reservations").json() == {"reservations": []}
    assert client.post("/reservations", json=payload).status_code == 200
    missing = client.delete(f"/reservations/{reservation_id}")
    assert missing.status_code == 404
    assert missing.json() == {"error": "not found"}
