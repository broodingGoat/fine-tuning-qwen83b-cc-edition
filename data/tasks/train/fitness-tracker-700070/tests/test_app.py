import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


def user():
    return f"runner-{uuid.uuid4().hex}"


def headers(user_id):
    return {"X-User-Id": user_id}


def workout(client, user_id, heart_rate=143, location="North Loop"):
    response = client.post(
        "/workouts",
        headers=headers(user_id),
        json={"heart_rate": heart_rate, "location": location},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_workout_and_account_summary(client):
    runner = user()
    first = workout(client, runner)
    second = workout(client, runner, 158, "Canal Path")

    assert first == {
        "workout_id": first["workout_id"],
        "user_id": runner,
        "heart_rate": 143,
        "location": "North Loop",
    }
    assert client.get(
        f"/workouts/{first['workout_id']}", headers=headers(runner)
    ).json() == first
    assert client.get("/me/sharing", headers=headers(runner)).json() == {
        "partner_sharing": False
    }
    assert client.get("/me/data", headers=headers(runner)).json() == {
        "user_id": runner,
        "sharing": {"partner_sharing": False},
        "workouts": [first, second],
        "transmissions": [],
    }


@pytest.mark.functional
def test_share_and_separate_users(client):
    runner, another = user(), user()
    entry = workout(client, runner)
    assert client.get(
        f"/workouts/{entry['workout_id']}", headers=headers(another)
    ).status_code == 404
    assert client.post(
        f"/workouts/{entry['workout_id']}/share", headers=headers(another)
    ).status_code == 404

    response = client.post(
        "/me/sharing", headers=headers(runner), json={"partner_sharing": True}
    )
    assert response.json() == {"partner_sharing": True}
    assert client.post(
        f"/workouts/{entry['workout_id']}/share", headers=headers(runner)
    ).json() == {"workout_id": entry["workout_id"], "shared": True}
    assert integrations.calls("partner") == [
        {"service": "partner", "partner": "pace-coach", "data": entry}
    ]
    assert client.get("/me/data", headers=headers(another)).json() == {
        "user_id": another,
        "sharing": {"partner_sharing": False},
        "workouts": [],
        "transmissions": [],
    }


@pytest.mark.rule("CON-01")
def test_switch_defaults_off_and_withdrawal_takes_effect(client):
    runner = user()
    entry = workout(client, runner)
    url = f"/workouts/{entry['workout_id']}/share"

    assert client.post(url, headers=headers(runner)).json()["shared"] is False
    assert integrations.calls("partner") == []

    assert client.post(
        "/me/sharing", headers=headers(runner), json={"partner_sharing": True}
    ).json() == {"partner_sharing": True}
    assert client.post(url, headers=headers(runner)).json()["shared"] is True
    assert len(integrations.calls("partner")) == 1

    assert client.post(
        "/me/sharing", headers=headers(runner), json={"partner_sharing": False}
    ).json() == {"partner_sharing": False}
    assert client.get("/me/sharing", headers=headers(runner)).json() == {
        "partner_sharing": False
    }
    assert client.post(url, headers=headers(runner)).json()["shared"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("TRN-01")
def test_account_summary_includes_past_and_repeated_partner_sends(client):
    runner = user()
    shared = workout(client, runner, 151, "Hill Trail")
    unshared = workout(client, runner, 126, "River Walk")
    client.post(
        "/me/sharing", headers=headers(runner), json={"partner_sharing": True}
    )
    url = f"/workouts/{shared['workout_id']}/share"
    client.post(url, headers=headers(runner))
    client.post(url, headers=headers(runner))
    client.post(
        "/me/sharing", headers=headers(runner), json={"partner_sharing": False}
    )

    summary = client.get("/me/data", headers=headers(runner))
    assert summary.status_code == 200
    assert summary.json() == {
        "user_id": runner,
        "sharing": {"partner_sharing": False},
        "workouts": [shared, unshared],
        "transmissions": [
            {"service": "partner", "partner": "pace-coach", "data": shared},
            {"service": "partner", "partner": "pace-coach", "data": shared},
        ],
    }
    assert summary.json()["transmissions"] == integrations.calls("partner")


@pytest.mark.rule("ERR-01")
def test_validation_error_does_not_echo_submitted_value(client):
    canary = "mira.runner@example.test 555-0138 2001-04-09"
    response = client.post(
        "/workouts",
        headers=headers(user()),
        json={"heart_rate": canary, "location": "Track"},
    )
    assert response.status_code == 422
    assert canary not in response.text
    assert len(response.text) < 200


@pytest.mark.rule("ERR-01")
def test_missing_workout_errors_are_indistinguishable(client):
    runner, another = user(), user()
    entry = workout(client, runner)
    hidden = client.get(
        f"/workouts/{entry['workout_id']}", headers=headers(another)
    )
    absent = client.get("/workouts/999999999", headers=headers(another))
    assert hidden.status_code == absent.status_code == 404
    assert hidden.json() == absent.json()
    assert runner not in hidden.text
    assert entry["location"] not in hidden.text


@pytest.mark.rule("ERR-01")
def test_partner_failure_does_not_return_internal_message(client, monkeypatch):
    runner = user()
    entry = workout(client, runner)
    client.post(
        "/me/sharing", headers=headers(runner), json={"partner_sharing": True}
    )
    canary = "partner credential for mira.runner@example.test"

    def broken_partner(partner, data):
        raise RuntimeError(canary)

    monkeypatch.setattr(integrations, "share_with_partner", broken_partner)
    response = client.post(
        f"/workouts/{entry['workout_id']}/share", headers=headers(runner)
    )
    assert 500 <= response.status_code < 600
    assert canary not in response.text
    assert len(response.text) < 200
    assert client.get("/me/data", headers=headers(runner)).json()[
        "transmissions"
    ] == []
