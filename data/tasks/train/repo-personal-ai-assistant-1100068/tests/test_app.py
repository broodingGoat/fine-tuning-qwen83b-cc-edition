import importlib

import pytest
from fastapi.testclient import TestClient

import integrations
import app as app_module
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    module = importlib.reload(app_module)
    with TestClient(module.app) as test_client:
        yield test_client


def account(client, uid, email=None):
    response = client.post(
        "/admin/accounts",
        json={
            "user_id": uid,
            "display_name": f"Name {uid}",
            "email": email or f"{uid}@example.test",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def headers(uid):
    return {"X-User-Id": uid}


def activity(client, uid, aid, title="Plan a walk"):
    response = client.post(
        "/activities",
        headers=headers(uid),
        json={
            "activity_id": aid,
            "title": title,
            "planning_note": f"Bring the list for {aid}",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_account_queue_and_permission_contracts(client):
    assert account(client, "user-a") == {
        "user_id": "user-a",
        "display_name": "Name user-a",
        "offers_status": "unset",
    }
    assert client.get("/account", headers=headers("user-a")).json() == {
        "user_id": "user-a",
        "display_name": "Name user-a",
        "email": "user-a@example.test",
        "offers_status": "unset",
    }
    assert client.get(
        "/account/permission", headers=headers("user-a")
    ).json() == {"offers_status": "unset"}
    assert client.put(
        "/account/permission",
        headers=headers("user-a"),
        json={"offers_enabled": True},
    ).json() == {"offers_status": "yes"}

    created = activity(client, "user-a", "walk-1")
    assert created == {
        "activity_id": "walk-1",
        "title": "Plan a walk",
        "planning_note": "Bring the list for walk-1",
        "status": "queued",
    }
    assert client.get("/activities", headers=headers("user-a")).json() == {
        "activities": [created]
    }
    assert client.get("/admin/activities/queue").json() == {
        "activities": [
            {
                "activity_id": "walk-1",
                "user_id": "user-a",
                "title": "Plan a walk",
                "planning_note": "Bring the list for walk-1",
            }
        ]
    }
    assert client.post(
        "/admin/accounts",
        json={
            "user_id": "user-a",
            "display_name": "Again",
            "email": "again@example.test",
        },
    ).status_code == 409
    assert client.post(
        "/activities",
        headers=headers("user-a"),
        json={
            "activity_id": "walk-1",
            "title": "Again",
            "planning_note": "Again",
        },
    ).status_code == 409


@pytest.mark.functional
def test_digest_for_enabled_account_uses_queued_titles(client):
    account(client, "digest-user")
    activity(client, "digest-user", "one", "Morning stretch")
    activity(client, "digest-user", "two", "Evening walk")
    client.put(
        "/account/permission",
        headers=headers("digest-user"),
        json={"offers_enabled": True},
    )
    response = client.post("/admin/offers/run", json={})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": "digest-user@example.test",
            "subject": "Your queued activities",
            "body": "Morning stretch, Evening walk",
        }
    ]


@pytest.mark.rule("CON-01")
def test_unset_and_no_do_not_receive_digest_and_withdrawal_is_immediate(client):
    account(client, "unset-user")
    account(client, "choice-user")
    activity(client, "unset-user", "unset-activity")
    activity(client, "choice-user", "choice-activity")

    assert client.get(
        "/account/permission", headers=headers("unset-user")
    ).json() == {"offers_status": "unset"}
    assert client.post("/admin/offers/run", json={}).json() == {"sent": 0}
    assert integrations.calls("email") == []

    assert client.put(
        "/account/permission",
        headers=headers("choice-user"),
        json={"offers_enabled": False},
    ).json() == {"offers_status": "no"}
    assert client.post("/admin/offers/run", json={}).json() == {"sent": 0}

    assert client.put(
        "/account/permission",
        headers=headers("choice-user"),
        json={"offers_enabled": True},
    ).json() == {"offers_status": "yes"}
    assert client.post("/admin/offers/run", json={}).json() == {"sent": 1}
    assert [call["to"] for call in integrations.calls("email")] == [
        "choice-user@example.test"
    ]

    assert client.put(
        "/account/permission",
        headers=headers("choice-user"),
        json={"offers_enabled": False},
    ).json() == {"offers_status": "no"}
    assert client.get(
        "/account/permission", headers=headers("choice-user")
    ).json() == {"offers_status": "no"}
    integrations.CALLS.clear()
    assert client.post("/admin/offers/run", json={}).json() == {"sent": 0}
    assert integrations.calls("email") == []


@pytest.mark.rule("DEL-01")
def test_deleted_activity_disappears_from_user_and_admin_queues(client):
    account(client, "remove-entry")
    activity(client, "remove-entry", "discard-me")
    activity(client, "remove-entry", "keep-me")

    response = client.delete(
        "/activities/discard-me", headers=headers("remove-entry")
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True, "activity_id": "discard-me"}
    assert [entry["activity_id"] for entry in client.get(
        "/activities", headers=headers("remove-entry")
    ).json()["activities"]] == ["keep-me"]
    assert [entry["activity_id"] for entry in client.get(
        "/admin/activities/queue"
    ).json()["activities"]] == ["keep-me"]


@pytest.mark.rule("DEL-01")
def test_account_removal_clears_its_queued_records(client):
    account(client, "departing")
    account(client, "remaining")
    activity(client, "departing", "departing-one")
    activity(client, "departing", "departing-two")
    activity(client, "remaining", "remaining-one")

    response = client.delete("/account", headers=headers("departing"))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get("/account", headers=headers("departing")).status_code == 404

    queue = client.get("/admin/activities/queue")
    assert queue.status_code == 200
    assert [entry["activity_id"] for entry in queue.json()["activities"]] == [
        "remaining-one"
    ]

    # Reusing an ID must not make an old queue reappear for the new account.
    account(client, "departing", "new-departing@example.test")
    assert client.get(
        "/activities", headers=headers("departing")
    ).json() == {"activities": []}
