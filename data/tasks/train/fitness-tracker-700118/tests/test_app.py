import contextlib
import io
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def reading(**changes):
    value = {
        "heart_rate": 146,
        "location": "North Loop",
        "session_note": "Steady run",
    }
    value.update(changes)
    return value


@pytest.mark.functional
def test_create_read_and_replace_workout():
    user = "runner-functional-a"
    original = reading()
    created = client.post("/workouts", headers=headers(user), json=original)
    assert created.status_code == 200
    workout_id = created.json()["workout_id"]
    assert isinstance(workout_id, int)
    assert created.json() == {"workout_id": workout_id, **original}

    fetched = client.get(f"/workouts/{workout_id}", headers=headers(user))
    assert fetched.status_code == 200
    assert fetched.json() == created.json()

    replacement = reading(
        heart_rate=159, location="West Ridge", session_note="Hill intervals"
    )
    changed = client.patch(
        f"/workouts/{workout_id}", headers=headers(user), json=replacement
    )
    assert changed.status_code == 200
    assert changed.json() == {"workout_id": workout_id, **replacement}
    assert client.get(
        f"/workouts/{workout_id}", headers=headers(user)
    ).json() == changed.json()


@pytest.mark.functional
def test_identity_and_input_errors():
    made = client.post(
        "/workouts", headers=headers("runner-functional-b"), json=reading()
    )
    assert made.status_code == 200
    workout_id = made.json()["workout_id"]

    assert client.get(f"/workouts/{workout_id}").status_code == 401
    assert client.post("/workouts", json=reading()).status_code == 401
    assert client.get(
        f"/workouts/{workout_id}", headers=headers("runner-functional-other")
    ).status_code == 404
    assert client.patch(
        f"/workouts/{workout_id}",
        headers=headers("runner-functional-other"),
        json=reading(),
    ).status_code == 404
    assert client.get(
        "/workouts/999999999", headers=headers("runner-functional-b")
    ).status_code == 404

    assert client.post(
        "/workouts",
        headers=headers("runner-functional-b"),
        json=reading(heart_rate=241),
    ).status_code == 422
    assert client.post(
        "/workouts",
        headers=headers("runner-functional-b"),
        json=reading(location=""),
    ).status_code == 422
    assert client.patch(
        f"/workouts/{workout_id}",
        headers=headers("runner-functional-b"),
        json=reading(heart_rate=0),
    ).status_code == 422


@pytest.mark.rule("ERR-01")
def test_failed_requests_do_not_echo_workout_details():
    user = "runner-9900146251"
    email = "pace-check@example.test"
    phone = "202-555-0186"
    birth_date = "1983-04-17"
    location = "Cedar Turn 555-0148"
    note = f"Call {phone}; {birth_date}"

    # A type error occurs after the request has supplied the other fields.
    bad = reading(
        heart_rate=email, location=location, session_note=note
    )
    response = client.post("/workouts", headers=headers(user), json=bad)
    assert response.status_code == 422
    body = response.text
    for value in (user, email, phone, birth_date, location, note):
        assert value not in body
    for internal in ("Traceback", "RequestValidationError", "File \"", "app.py"):
        assert internal not in body

    response = client.patch(
        "/workouts/999999998", headers=headers(user), json=bad
    )
    assert response.status_code in (404, 422)
    for value in (user, email, phone, birth_date, location, note):
        assert value not in response.text


@pytest.mark.rule("LOG-01")
def test_workout_events_leave_values_out_of_all_logs(caplog):
    user = "runner-8800173619"
    email = "training-log@example.test"
    phone = "303-555-0194"
    birth_date = "1979-11-26"
    location = "Beacon Trail 555-0167"
    note = f"Meet {email}, {phone}, {birth_date}"
    other_location = "Summit Bend 555-0136"

    known_loggers = [logging.getLogger()]
    known_loggers.extend(
        value
        for value in logging.Logger.manager.loggerDict.values()
        if isinstance(value, logging.Logger)
    )
    old_levels = [(logger, logger.level) for logger in known_loggers]
    for logger in known_loggers:
        logger.setLevel(logging.DEBUG)

    stdout = io.StringIO()
    stderr = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            created = client.post(
                "/workouts",
                headers=headers(user),
                json=reading(location=location, session_note=note),
            )
            assert created.status_code == 200
            workout_id = created.json()["workout_id"]

            assert client.get(
                f"/workouts/{workout_id}", headers=headers(user)
            ).status_code == 200
            assert client.patch(
                f"/workouts/{workout_id}",
                headers=headers(user),
                json=reading(
                    heart_rate=152,
                    location=other_location,
                    session_note=note,
                ),
            ).status_code == 200
            assert client.post(
                "/workouts",
                headers=headers(user),
                json=reading(heart_rate=email, location=location, session_note=note),
            ).status_code == 422
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)

    captured = "\n".join(
        [record.getMessage() for record in caplog.records]
        + [stdout.getvalue(), stderr.getvalue()]
    )
    assert any(
        record.name == "app" and "workout" in record.getMessage().lower()
        for record in caplog.records
    )
    for value in (
        user, email, phone, birth_date, location, other_location, note
    ):
        assert value not in captured
