import itertools

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)
numbers = itertools.count(10000)


def room():
    response = client.post("/rooms", json={"number": next(numbers)})
    assert response.status_code == 200
    return response.json()["id"]


def interval(room_id, start, end, kind="meeting"):
    return client.post(
        f"/rooms/{room_id}/intervals",
        json={"start": start, "end": end, "kind": kind},
    )


def assert_error(response, status):
    assert response.status_code == status
    assert isinstance(response.json().get("error"), str)
    assert response.json()["error"]


@pytest.mark.functional
def test_create_room_and_empty_schedule():
    room_id = room()
    response = client.get(f"/rooms/{room_id}/intervals")
    assert response.status_code == 200
    assert response.json() == {"intervals": []}


@pytest.mark.functional
def test_room_numbers_must_be_unique_positive_integers():
    number = next(numbers)
    first = client.post("/rooms", json={"number": number})
    assert first.status_code == 200
    assert set(first.json()) == {"id"}
    assert_error(client.post("/rooms", json={"number": number}), 409)
    for value in (0, -1, True, "12"):
        assert_error(client.post("/rooms", json={"number": value}), 400)


@pytest.mark.functional
def test_missing_and_ill_typed_room_input():
    assert_error(client.post("/rooms", json={}), 400)
    assert_error(client.post("/rooms", json={"number": []}), 400)


@pytest.mark.functional
def test_adjacent_intervals_and_sorted_listing():
    rid = room()
    later = interval(rid, 60, 120, "blocked")
    earlier = interval(rid, 0, 60)
    final = interval(rid, 120, 1440)
    assert all(r.status_code == 200 for r in (later, earlier, final))
    ids = [r.json()["id"] for r in (earlier, later, final)]
    response = client.get(f"/rooms/{rid}/intervals")
    assert response.status_code == 200
    assert response.json() == {
        "intervals": [
            {"id": ids[0], "start": 0, "end": 60, "kind": "meeting"},
            {"id": ids[1], "start": 60, "end": 120, "kind": "blocked"},
            {"id": ids[2], "start": 120, "end": 1440, "kind": "meeting"},
        ]
    }


@pytest.mark.functional
def test_overlap_and_identical_intervals_conflict():
    rid = room()
    assert interval(rid, 100, 200).status_code == 200
    assert_error(interval(rid, 150, 250), 409)
    assert_error(interval(rid, 100, 200), 409)
    assert_error(interval(rid, 50, 101), 409)


@pytest.mark.functional
def test_different_rooms_can_use_same_time():
    first, second = room(), room()
    assert interval(first, 20, 40).status_code == 200
    assert interval(second, 20, 40).status_code == 200


@pytest.mark.functional
def test_invalid_time_bounds():
    rid = room()
    for start, end in ((0, 0), (20, 10), (-1, 10), (0, 1441), (1440, 1441)):
        assert_error(interval(rid, start, end), 400)
    assert client.get(f"/rooms/{rid}/intervals").json() == {"intervals": []}


@pytest.mark.functional
def test_missing_and_ill_typed_interval_fields():
    rid = room()
    for payload in (
        {},
        {"start": 1, "end": 2},
        {"start": True, "end": 2, "kind": "meeting"},
        {"start": 1, "end": "2", "kind": "meeting"},
        {"start": 1, "end": 2, "kind": 7},
    ):
        assert_error(client.post(f"/rooms/{rid}/intervals", json=payload), 400)


@pytest.mark.functional
def test_invalid_kind_has_exact_error():
    rid = room()
    response = interval(rid, 1, 2, "other")
    assert response.status_code == 422
    assert response.json() == {"error": "invalid kind"}


@pytest.mark.functional
def test_unknown_room_id():
    unknown = 999999999
    assert_error(client.get(f"/rooms/{unknown}/intervals"), 404)
    assert_error(interval(unknown, 0, 10), 404)
    assert_error(client.delete(f"/rooms/{unknown}/intervals/1"), 404)


@pytest.mark.functional
def test_delete_checks_room_and_releases_time():
    first, second = room(), room()
    created = interval(first, 30, 50)
    assert created.status_code == 200
    iid = created.json()["id"]
    assert_error(client.delete(f"/rooms/{second}/intervals/{iid}"), 404)
    deleted = client.delete(f"/rooms/{first}/intervals/{iid}")
    assert deleted.status_code == 200
    assert deleted.json() == {"id": iid, "status": "deleted"}
    assert_error(client.delete(f"/rooms/{first}/intervals/{iid}"), 404)
    assert client.get(f"/rooms/{first}/intervals").json() == {"intervals": []}
    assert interval(first, 30, 50).status_code == 200
