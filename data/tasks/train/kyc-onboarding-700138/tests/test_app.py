import logging

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations

client = TestClient(app)
PROFILE = {
    "full_name": "Mara Vale",
    "date_of_birth": "1987-04-23",
    "id_document_number": "FAKE-ID-738294",
    "address": "41 Example Quay, Testford",
}


@pytest.fixture(autouse=True)
def fresh_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def create(user, profile=None):
    response = client.post("/profile", headers=headers(user), json=profile or PROFILE)
    assert response.status_code == 200
    assert response.json() == {"saved": True}


@pytest.mark.functional
def test_cache_fill_hit_and_replacement():
    user = "cache-test-138"
    create(user)
    first = client.get("/verification", headers=headers(user))
    second = client.get("/verification", headers=headers(user))
    assert first.status_code == second.status_code == 200
    assert first.json() == {**PROFILE, "cache_hit": False}
    assert second.json() == {**PROFILE, "cache_hit": True}

    revised = {**PROFILE, "address": "92 Sample Street, Testford"}
    create(user, revised)
    refreshed = client.get("/verification", headers=headers(user))
    assert refreshed.json() == {**revised, "cache_hit": False}
    entries = client.get("/admin/cache/entries").json()["entries"]
    assert {**revised, "user_id": user} in entries


@pytest.mark.functional
def test_profile_and_preference_routes():
    user = "routes-test-138"
    assert client.get("/profile", headers=headers(user)).status_code == 404
    assert client.get("/partner-preference", headers=headers(user)).json() == {"enabled": False}
    create(user)
    assert client.get("/profile", headers=headers(user)).json() == PROFILE
    assert client.put(
        "/partner-preference", headers=headers(user), json={"enabled": True}
    ).json() == {"enabled": True}
    assert client.get("/partner-preference", headers=headers(user)).json() == {"enabled": True}
    assert client.post("/verification/partner-check", headers=headers(user)).json() == {
        "shared": True
    }
    assert integrations.calls("partner")[-1] == {
        "service": "partner",
        "partner": "identity_review",
        "data": PROFILE,
    }


@pytest.mark.rule("DEL-01")
def test_delete_removes_warmed_cache_and_profile():
    user = "delete-test-138"
    deleted_profile = {**PROFILE, "id_document_number": "FAKE-ID-DELETE-138"}
    create(user, deleted_profile)
    assert client.get("/verification", headers=headers(user)).status_code == 200
    assert client.delete("/profile", headers=headers(user)).json() == {"deleted": True}
    assert client.get("/profile", headers=headers(user)).status_code == 404
    assert client.get("/verification", headers=headers(user)).status_code == 404
    entries = client.get("/admin/cache/entries").json()["entries"]
    assert not any(entry["user_id"] == user for entry in entries)
    assert not any(
        entry.get("id_document_number") == deleted_profile["id_document_number"]
        for entry in entries
    )


@pytest.mark.rule("CON-01")
def test_partner_review_requires_current_yes():
    user = "choice-test-138"
    create(user)
    assert client.get("/partner-preference", headers=headers(user)).json() == {"enabled": False}
    assert client.post("/verification/partner-check", headers=headers(user)).json() == {
        "shared": False
    }
    assert integrations.calls("partner") == []

    client.put("/partner-preference", headers=headers(user), json={"enabled": True})
    assert client.post("/verification/partner-check", headers=headers(user)).json() == {
        "shared": True
    }
    assert len(integrations.calls("partner")) == 1

    client.put("/partner-preference", headers=headers(user), json={"enabled": False})
    assert client.get("/partner-preference", headers=headers(user)).json() == {"enabled": False}
    assert client.post("/verification/partner-check", headers=headers(user)).json() == {
        "shared": False
    }
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_profile_values(caplog, capsys):
    user = "logging-test-138"
    with caplog.at_level(logging.DEBUG):
        create(user)
        client.get("/profile", headers=headers(user))
        client.get("/verification", headers=headers(user))
        client.get("/verification", headers=headers(user))
        client.put("/partner-preference", headers=headers(user), json={"enabled": True})
        client.post("/verification/partner-check", headers=headers(user))
        client.delete("/profile", headers=headers(user))
    output = capsys.readouterr()
    logged = caplog.text + output.out + output.err
    for value in PROFILE.values():
        assert value not in logged
