import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def create(grid):
    response = client.post("/grids", json={"grid": grid})
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_create_and_read_rectangular_grid():
    grid_id = create([[1, -2, 0], [3, 4, 5]])
    response = client.get(f"/grids/{grid_id}")
    assert response.status_code == 200
    assert response.json() == {"id": grid_id, "grid": [[1, -2, 0], [3, 4, 5]]}


@pytest.mark.functional
def test_ids_increase_and_are_not_reused():
    first = create([[0]])
    deleted = client.delete(f"/grids/{first}")
    assert deleted.status_code == 200
    assert deleted.json() == {"id": first, "status": "deleted"}
    second = create([[0]])
    assert second > first


@pytest.mark.functional
def test_add_updates_grid_and_result_can_exceed_input_range():
    grid_id = create([[9, -9], [0, 2]])
    response = client.post(
        f"/grids/{grid_id}/add", json={"grid": [[9, -9], [3, -2]]}
    )
    expected = {"id": grid_id, "grid": [[18, -18], [3, 0]]}
    assert response.status_code == 200
    assert response.json() == expected
    assert client.get(f"/grids/{grid_id}").json() == expected


@pytest.mark.functional
def test_repeated_addition():
    grid_id = create([[1]])
    for expected in (3, 5):
        response = client.post(f"/grids/{grid_id}/add", json={"grid": [[2]]})
        assert response.status_code == 200
        assert response.json() == {"id": grid_id, "grid": [[expected]]}


@pytest.mark.functional
def test_transpose_rectangular_grid():
    grid_id = create([[1, 2, 3], [4, 5, 6]])
    response = client.post(
        f"/grids/{grid_id}/transform", json={"mode": "transpose"}
    )
    assert response.status_code == 200
    assert response.json() == {"id": grid_id, "grid": [[1, 4], [2, 5], [3, 6]]}


@pytest.mark.functional
def test_clockwise_rotation_then_horizontal_flip():
    grid_id = create([[1, 2, 3], [4, 5, 6]])
    rotated = client.post(
        f"/grids/{grid_id}/transform", json={"mode": "rotate_cw"}
    )
    assert rotated.status_code == 200
    assert rotated.json() == {"id": grid_id, "grid": [[4, 1], [5, 2], [6, 3]]}

    flipped = client.post(
        f"/grids/{grid_id}/transform", json={"mode": "flip_horizontal"}
    )
    assert flipped.status_code == 200
    assert flipped.json() == {"id": grid_id, "grid": [[1, 4], [2, 5], [3, 6]]}


@pytest.mark.functional
def test_invalid_creation_inputs():
    payloads = [
        {},
        {"grid": []},
        {"grid": [[]]},
        {"grid": [[1], [2, 3]]},
        {"grid": [[True]]},
        {"grid": [[10]]},
        {"grid": [[1.5]]},
        {"grid": [[0, 0, 0, 0, 0]]},
        {"grid": [[0], [0], [0], [0], [0]]},
        {"grid": "not a grid"},
    ]
    for payload in payloads:
        response = client.post("/grids", json=payload)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_invalid_addition_does_not_mutate_grid():
    grid_id = create([[1, 2]])
    for payload in ({"grid": [[3], [4]]}, {"grid": [[None, 1]]}, {}):
        response = client.post(f"/grids/{grid_id}/add", json=payload)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}
    assert client.get(f"/grids/{grid_id}").json()["grid"] == [[1, 2]]


@pytest.mark.functional
def test_invalid_transform_modes_do_not_mutate_grid():
    grid_id = create([[1, 2]])
    for payload, message in (
        ({"mode": "diagonal"}, "invalid mode"),
        ({"mode": 4}, "invalid input"),
        ({}, "invalid input"),
    ):
        response = client.post(f"/grids/{grid_id}/transform", json=payload)
        assert response.status_code == 422
        assert response.json() == {"error": message}
    assert client.get(f"/grids/{grid_id}").json()["grid"] == [[1, 2]]


@pytest.mark.functional
def test_delete_unknown_ids_and_duplicate_grids():
    original = [[7]]
    first = create(original)
    second = create(original)

    response = client.delete(f"/grids/{first}")
    assert response.status_code == 200
    assert response.json() == {"id": first, "status": "deleted"}
    assert client.get(f"/grids/{second}").json() == {
        "id": second,
        "grid": original,
    }

    for method, path, payload in (
        ("get", f"/grids/{first}", None),
        ("delete", f"/grids/{first}", None),
        ("post", f"/grids/{first}/add", {"grid": [[1]]}),
        ("post", f"/grids/{first}/transform", {"mode": "transpose"}),
    ):
        kwargs = {"json": payload} if payload is not None else {}
        result = getattr(client, method)(path, **kwargs)
        assert result.status_code == 404
        assert result.json() == {"error": "not found"}
