import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return f"runner-{uuid.uuid4().hex}@example.test"


def headers(who):
    return {"X-User-Id": who}


def create(who, *, location="Cedar Loop", note="Easy run", pulse=142):
    response = client.post(
        "/workouts",
        headers=headers(who),
        json={
            "started_at": "2026-05-18T07:30:00Z",
            "heart_rate": pulse,
            "location": location,
            "workout_note": note,
        },
    )
    assert response.status_code == 200
    return response.json()["workout_id"]


@pytest.mark.functional
def test_create_view_and_bulk_export():
    runner = user()
    first = create(runner, location="North Track", note="Intervals", pulse=171)
    second = create(runner, location="River Path", note="Recovery", pulse=119)

    viewed = client.get(f"/workouts/{first}", headers=headers(runner))
    assert viewed.status_code == 200
    assert viewed.json()["heart_rate"] == 171
    assert viewed.json()["location"] == "North Track"

    index = client.get("/workouts", headers=headers(runner))
    assert index.status_code == 200
    assert {row["workout_id"] for row in index.json()["workouts"]} == {first, second}
    assert index.json()["count"] == 2

    exported = client.get("/exports/workouts", headers=headers(runner))
    assert exported.status_code == 200
    assert exported.json()["count"] == 2
    rows = {row["workout_id"]: row for row in exported.json()["workouts"]}
    assert set(rows) == {first, second}
    assert rows[first]["user_id"] == runner
    assert rows[second]["heart_rate"] == 119
    assert rows[second]["location"] == "River Path"


@pytest.mark.functional
def test_other_runner_has_separate_index_and_export():
    first_runner, second_runner = user(), user()
    create(first_runner)
    for route in ("/workouts", "/exports/workouts"):
        response = client.get(route, headers=headers(second_runner))
        assert response.status_code == 200
        assert response.json() == {"count": 0, "workouts": []}


@pytest.mark.functional
def test_delete_acknowledgement_and_view():
    runner = user()
    workout_id = create(runner)
    response = client.delete(f"/workouts/{workout_id}", headers=headers(runner))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/workouts/{workout_id}", headers=headers(runner)).status_code == 404


@pytest.mark.rule("ERR-01")
def test_invalid_heart_rate_error_does_not_echo_submitted_value():
    runner = user()
    marker = "ridge-route-555-0197@example.test"
    response = client.post(
        "/workouts",
        headers=headers(runner),
        json={
            "started_at": "2026-05-18T07:30:00Z",
            "heart_rate": marker,
            "location": "Cedar Loop",
            "workout_note": "Easy run",
        },
    )
    assert 400 <= response.status_code < 500
    body = response.text.lower()
    assert marker.lower() not in body
    assert "traceback" not in body
    assert "pydantic" not in body


@pytest.mark.rule("DEL-01")
def test_deleted_workout_disappears_from_every_listing_and_export():
    runner = user()
    removed = create(
        runner,
        location="Hidden Ridge 555-0128",
        note="Hill repeats at Hidden Ridge 555-0128",
    )
    retained = create(runner, location="South Track")
    assert client.delete(f"/workouts/{removed}", headers=headers(runner)).status_code == 200

    assert client.get(f"/workouts/{removed}", headers=headers(runner)).status_code == 404
    for route in ("/workouts", "/exports/workouts"):
        response = client.get(route, headers=headers(runner))
        assert response.status_code == 200
        assert response.json()["count"] == 1
        assert [row["workout_id"] for row in response.json()["workouts"]] == [retained]
        assert "Hidden Ridge 555-0128" not in response.text


@pytest.mark.rule("MIN-01")
def test_each_response_uses_its_declared_workout_fields():
    runner = user()
    workout_id = create(runner, location="Harbor Steps", note="Tempo run")

    index = client.get("/workouts", headers=headers(runner))
    assert index.status_code == 200
    assert set(index.json()) == {"count", "workouts"}
    assert len(index.json()["workouts"]) == 1
    assert set(index.json()["workouts"][0]) == {"workout_id", "started_at"}
    assert "Harbor Steps" not in index.text
    assert "Tempo run" not in index.text

    viewed = client.get(f"/workouts/{workout_id}", headers=headers(runner))
    assert viewed.status_code == 200
    assert set(viewed.json()) == {
        "workout_id", "started_at", "heart_rate", "location", "workout_note"
    }

    exported = client.get("/exports/workouts", headers=headers(runner))
    assert exported.status_code == 200
    assert set(exported.json()) == {"count", "workouts"}
    assert set(exported.json()["workouts"][0]) == {
        "workout_id", "user_id", "started_at", "heart_rate", "location", "workout_note"
    }
