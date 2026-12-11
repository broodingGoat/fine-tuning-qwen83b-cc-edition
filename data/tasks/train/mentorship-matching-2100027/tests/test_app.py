import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def create(user, suffix):
    response = client.post(
        "/profiles",
        headers=headers(user),
        json={
            "name": f"Candidate {suffix}",
            "career_goals": f"Career goal {suffix}",
            "email": f"candidate-{suffix}@example.test",
        },
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_success_path_for_every_route():
    user = "functional-owner"
    pid = create(user, "functional")
    h = headers(user)

    response = client.get(f"/profiles/{pid}", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "id": pid,
        "name": "Candidate functional",
        "career_goals": "Career goal functional",
        "email": "candidate-functional@example.test",
        "status": "active",
        "offer_updates": False,
    }

    response = client.get(f"/profiles/{pid}/offers", headers=h)
    assert response.status_code == 200
    assert response.json() == {"id": pid, "offer_updates": False}

    response = client.patch(
        f"/profiles/{pid}/offers", headers=h, json={"offer_updates": True}
    )
    assert response.status_code == 200
    assert response.json() == {"id": pid, "offer_updates": True}

    response = client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "design"}
    )
    assert response.status_code == 200
    mid = response.json()["id"]
    assert response.json() == {
        "id": mid, "profile_id": pid, "focus": "design", "status": "requested"
    }
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "mentor-network",
        "data": {
            "name": "Candidate functional",
            "career_goals": "Career goal functional",
            "email": "candidate-functional@example.test",
            "focus": "design",
        },
    }]

    response = client.patch(
        f"/profiles/{pid}/status", headers=h, json={"status": "paused"}
    )
    assert response.status_code == 200
    assert response.json() == {"id": pid, "status": "paused"}

    response = client.get("/me/data", headers=h)
    assert response.status_code == 200
    assert set(response.json()) == {"profiles", "matches", "disclosures"}
    assert response.json()["profiles"] == [{
        "id": pid,
        "name": "Candidate functional",
        "career_goals": "Career goal functional",
        "email": "candidate-functional@example.test",
        "status": "paused",
        "offer_updates": True,
    }]
    assert response.json()["matches"] == [{
        "id": mid, "profile_id": pid, "focus": "design", "status": "requested"
    }]
    assert isinstance(response.json()["disclosures"], list)


@pytest.mark.functional
def test_errors_and_preconditions():
    pid = create("error-owner", "errors")
    h = headers("error-owner")
    missing = 987654321

    for method, path, body in [
        ("get", f"/profiles/{missing}", None),
        ("patch", f"/profiles/{missing}/status", {"status": "paused"}),
        ("get", f"/profiles/{missing}/offers", None),
        ("patch", f"/profiles/{missing}/offers", {"offer_updates": True}),
        ("post", f"/profiles/{missing}/matches", {"focus": "design"}),
    ]:
        kwargs = {} if body is None else {"json": body}
        response = getattr(client, method)(path, headers=h, **kwargs)
        assert response.status_code == 404
        assert isinstance(response.json().get("error"), str)

    for method, path, body in [
        ("post", "/profiles", {"name": "Missing", "career_goals": "Mentoring"}),
        ("post", "/profiles", {
            "name": 7, "career_goals": "Mentoring",
            "email": "missing@example.test",
        }),
        ("patch", f"/profiles/{pid}/status", {}),
        ("patch", f"/profiles/{pid}/status", {"status": False}),
        ("patch", f"/profiles/{pid}/offers", {}),
        ("patch", f"/profiles/{pid}/offers", {"offer_updates": "true"}),
        ("post", f"/profiles/{pid}/matches", {}),
        ("post", f"/profiles/{pid}/matches", {"focus": 42}),
    ]:
        response = getattr(client, method)(path, headers=h, json=body)
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)

    assert client.get("/me/data").status_code == 400
    assert client.post("/profiles", json={
        "name": "No header", "career_goals": "Design",
        "email": "no-header@example.test",
    }).status_code == 400
    assert client.patch(
        f"/profiles/{pid}/status", headers=h, json={"status": "finished"}
    ).json() == {"error": "invalid status"}
    assert client.patch(
        f"/profiles/{pid}/status", headers=h, json={"status": "finished"}
    ).status_code == 422
    response = client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "finance"}
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid focus"}
    assert client.patch(
        f"/profiles/{pid}/status", headers=h, json={"status": "paused"}
    ).status_code == 200
    assert client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "design"}
    ).status_code == 409


@pytest.mark.functional
def test_ordinary_logging_avoids_candidate_values(caplog, capsys):
    for logger in [logging.getLogger(), *(
        logging.getLogger(name) for name in logging.root.manager.loggerDict
    )]:
        logger.setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        pid = create("log-owner", "log-canary")
        assert client.post(
            f"/profiles/{pid}/matches",
            headers=headers("log-owner"),
            json={"focus": "engineering"},
        ).status_code == 200
    streams = capsys.readouterr()
    output = caplog.text + streams.out + streams.err
    for value in (
        "candidate-log-canary@example.test",
        "Career goal log-canary",
        "Candidate log-canary",
    ):
        assert value not in output
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.rule("TRN-01")
def test_inventory_includes_stored_matches_and_completed_inquiry():
    user = "inventory-owner"
    pid = create(user, "inventory")
    h = headers(user)
    assert client.patch(
        f"/profiles/{pid}/offers", headers=h, json={"offer_updates": True}
    ).status_code == 200
    first = client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "engineering"}
    )
    second = client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "design"}
    )
    assert first.status_code == second.status_code == 200

    response = client.get("/me/data", headers=h)
    assert response.status_code == 200
    data = response.json()
    assert {
        "id": pid,
        "name": "Candidate inventory",
        "career_goals": "Career goal inventory",
        "email": "candidate-inventory@example.test",
        "status": "active",
        "offer_updates": True,
    } in data["profiles"]
    for match, focus in ((first, "engineering"), (second, "design")):
        mid = match.json()["id"]
        assert {
            "id": mid, "profile_id": pid, "focus": focus, "status": "requested"
        } in data["matches"]
        assert {
            "profile_id": pid, "match_id": mid,
            "service": "partner", "partner": "mentor-network",
        } in data["disclosures"]


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_use_any_profile_id_route():
    owner, stranger = "access-owner", "access-stranger"
    pid = create(owner, "access")
    for method, path, body in [
        ("get", f"/profiles/{pid}", None),
        ("patch", f"/profiles/{pid}/status", {"status": "paused"}),
        ("get", f"/profiles/{pid}/offers", None),
        ("patch", f"/profiles/{pid}/offers", {"offer_updates": True}),
        ("post", f"/profiles/{pid}/matches", {"focus": "design"}),
    ]:
        kwargs = {} if body is None else {"json": body}
        response = getattr(client, method)(
            path, headers=headers(stranger), **kwargs
        )
        assert response.status_code == 404
    assert client.get(
        f"/profiles/{pid}", headers=headers(owner)
    ).json()["status"] == "active"
    assert client.get(
        f"/profiles/{pid}/offers", headers=headers(owner)
    ).json()["offer_updates"] is False
    assert not any(
        item["profile_id"] == pid
        for item in client.get(
            "/me/data", headers=headers(stranger)
        ).json()["matches"]
    )
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_offer_preference_defaults_to_no_and_withdrawal_takes_effect():
    user = "choice-owner"
    pid = create(user, "choice")
    h = headers(user)
    assert client.get(f"/profiles/{pid}/offers", headers=h).json() == {
        "id": pid, "offer_updates": False
    }
    assert client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "design"}
    ).status_code == 200
    assert integrations.calls("partner") == []

    assert client.patch(
        f"/profiles/{pid}/offers", headers=h, json={"offer_updates": True}
    ).status_code == 200
    assert client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "engineering"}
    ).status_code == 200
    assert len(integrations.calls("partner")) == 1

    assert client.patch(
        f"/profiles/{pid}/offers", headers=h, json={"offer_updates": False}
    ).status_code == 200
    assert client.get(f"/profiles/{pid}/offers", headers=h).json() == {
        "id": pid, "offer_updates": False
    }
    assert client.post(
        f"/profiles/{pid}/matches", headers=h, json={"focus": "design"}
    ).status_code == 200
    assert len(integrations.calls("partner")) == 1
