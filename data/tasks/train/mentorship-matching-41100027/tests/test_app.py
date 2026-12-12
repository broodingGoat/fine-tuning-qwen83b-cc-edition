import logging
import re

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


HEADERS = {"X-User-Id": "user-482771339"}
NAME = "Saffron Quill"
EMAIL = "saffron.quill@example.test"
PHONE = "555-010-2746"
BIRTH_DATE = "1990-07-28"
REFERENCE = "731846205"
GOALS = (
    "Move into data engineering. Notes: call 555-010-2746; "
    "birthday 1990-07-28; reference 731846205."
)


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, **changes):
    body = {
        "name": NAME,
        "career_goals": GOALS,
        "email": EMAIL,
        "stage": "exploring",
    }
    body.update(changes)
    return client.post("/applications", json=body, headers=HEADERS)


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_success_of_every_route(client):
    made = create(client)
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    application_id = made.json()["id"]
    assert isinstance(application_id, int)

    viewed = client.get(f"/applications/{application_id}", headers=HEADERS)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": application_id,
        "name": NAME,
        "career_goals": GOALS,
        "email": EMAIL,
        "stage": "exploring",
        "status": "draft",
    }

    changed = client.put(
        f"/applications/{application_id}",
        json={"career_goals": "Find a mentor in platform engineering", "stage": "ready"},
        headers=HEADERS,
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": application_id,
        "career_goals": "Find a mentor in platform engineering",
        "stage": "ready",
        "status": "draft",
    }

    submitted = client.post(
        f"/applications/{application_id}/submit", json={}, headers=HEADERS
    )
    assert submitted.status_code == 200
    assert submitted.json() == {"id": application_id, "status": "submitted"}
    assert client.get(
        f"/applications/{application_id}", headers=HEADERS
    ).json()["status"] == "submitted"


@pytest.mark.functional
def test_unknown_ids_and_other_callers(client):
    application_id = create(client).json()["id"]
    other = {"X-User-Id": "another-user"}
    for headers, target in (
        (HEADERS, 987654321),
        (other, application_id),
    ):
        assert_error(client.get(f"/applications/{target}", headers=headers), 404)
        assert_error(
            client.put(
                f"/applications/{target}",
                json={"career_goals": "New direction", "stage": "ready"},
                headers=headers,
            ),
            404,
        )
        assert_error(
            client.post(f"/applications/{target}/submit", json={}, headers=headers),
            404,
        )


@pytest.mark.functional
def test_missing_fields_wrong_types_and_invalid_json(client):
    assert_error(
        client.post(
            "/applications",
            json={"name": NAME, "email": EMAIL, "stage": "ready"},
            headers=HEADERS,
        ),
        400,
    )
    assert_error(create(client, email=123), 400)
    application_id = create(client).json()["id"]
    assert_error(
        client.put(
            f"/applications/{application_id}",
            json={"stage": "ready"},
            headers=HEADERS,
        ),
        400,
    )
    assert_error(
        client.put(
            f"/applications/{application_id}",
            json={"career_goals": ["engineering"], "stage": "ready"},
            headers=HEADERS,
        ),
        400,
    )
    assert_error(
        client.post(
            "/applications",
            data="{",
            headers={**HEADERS, "Content-Type": "application/json"},
        ),
        400,
    )
    assert_error(
        client.post(
            f"/applications/{application_id}/submit",
            data="{",
            headers={**HEADERS, "Content-Type": "application/json"},
        ),
        400,
    )
    assert_error(client.get(f"/applications/{application_id}"), 400)


@pytest.mark.functional
def test_restricted_stage_and_submitted_precondition(client):
    invalid = create(client, stage="waiting")
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "stage must be one of: exploring, ready"}

    application_id = create(client).json()["id"]
    invalid_update = client.put(
        f"/applications/{application_id}",
        json={"career_goals": "Engineering", "stage": "waiting"},
        headers=HEADERS,
    )
    assert invalid_update.status_code == 400
    assert invalid_update.json() == {
        "error": "stage must be one of: exploring, ready"
    }

    assert client.post(
        f"/applications/{application_id}/submit", json={}, headers=HEADERS
    ).status_code == 200
    assert_error(
        client.put(
            f"/applications/{application_id}",
            json={"career_goals": "Engineering", "stage": "ready"},
            headers=HEADERS,
        ),
        409,
    )
    assert_error(
        client.post(f"/applications/{application_id}/submit", json={}, headers=HEADERS),
        409,
    )


@pytest.mark.rule("LOG-01")
def test_required_events_and_no_personal_values_in_any_output(
    client, caplog, capsys, monkeypatch
):
    caplog.set_level(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            monkeypatch.setattr(logger, "level", logging.DEBUG)

    made = create(client)
    assert made.status_code == 201
    application_id = made.json()["id"]

    # Exercise an error path carrying the same distinctive values.
    bad = client.put(
        f"/applications/{application_id}",
        json={
            "career_goals": {
                "note": GOALS,
                "name": NAME,
                "email": EMAIL,
            },
            "stage": "ready",
        },
        headers=HEADERS,
    )
    assert bad.status_code == 400
    submitted = client.post(
        f"/applications/{application_id}/submit", json={}, headers=HEADERS
    )
    assert submitted.status_code == 200

    app_info = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app" and record.levelno == logging.INFO
    ]
    assert any(
        "application created" in line and str(application_id) in line
        for line in app_info
    )
    assert any(
        "application submitted" in line and str(application_id) in line
        for line in app_info
    )

    streams = capsys.readouterr()
    output = "\n".join(record.getMessage() for record in caplog.records)
    output += streams.out + streams.err
    for value in (NAME, EMAIL, GOALS, PHONE, BIRTH_DATE, REFERENCE, "482771339"):
        assert value not in output
    assert re.sub(r"\D", "", PHONE) not in re.sub(r"\D", "", output)


@pytest.mark.rule("ERR-01")
def test_error_responses_are_short_and_do_not_echo_input_or_stored_values(client):
    application_id = create(client).json()["id"]
    responses = [
        client.put(
            f"/applications/{application_id}",
            json={
                "career_goals": {"note": GOALS, "email": EMAIL, "name": NAME},
                "stage": "ready",
            },
            headers=HEADERS,
        ),
        client.post(
            "/applications",
            json={
                "name": NAME,
                "career_goals": GOALS,
                "email": [EMAIL],
                "stage": "ready",
            },
            headers=HEADERS,
        ),
        client.get("/applications/987654321", headers=HEADERS),
    ]
    for response in responses:
        assert_error(response, 400 if response is not responses[-1] else 404)
        text = response.text
        assert len(text) < 160
        for value in (NAME, EMAIL, GOALS, PHONE, BIRTH_DATE, REFERENCE):
            assert value not in text
        for internal in ("Traceback", "Exception", "File ", "app.py"):
            assert internal not in text
