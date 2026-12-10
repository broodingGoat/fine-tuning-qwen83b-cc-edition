import logging

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def user(name):
    return {"X-User-Id": name}


def account(client, uid):
    response = client.post(
        "/account",
        headers=user(uid),
        json={
            "display_name": f"Maker {uid}",
            "contact_email": f"{uid}@example.test",
            "support_phone": "202-555-0148",
        },
    )
    assert response.status_code == 200
    return response.json()


def connection(client, uid, tag):
    response = client.post(
        "/connections",
        headers=user(uid),
        json={
            "provider": "CalendarBridge",
            "label": f"Assistant {tag}",
            "workspace_slug": f"workspace-{tag}",
            "credential_token": f"token-{tag}-73914",
            "billing_contact_email": f"billing-{tag}@example.test",
            "recovery_phone": "202-555-0197",
            "setup_note": f"Activation note {tag} 55281",
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_configuration_and_installation_workflow(client):
    uid = "workflow-user"
    assert account(client, uid) == {
        "display_name": f"Maker {uid}",
        "contact_email": f"{uid}@example.test",
    }
    created = connection(client, uid, "workflow")
    cid = created["id"]
    assert created["installation_status"] == "draft"

    listing = client.get("/connections", headers=user(uid))
    assert listing.status_code == 200
    assert created in listing.json()["items"]

    detail = client.get(f"/connections/{cid}", headers=user(uid))
    assert detail.status_code == 200
    assert detail.json()["label"] == "Assistant workflow"

    setup = client.get(f"/connections/{cid}/setup", headers=user(uid))
    assert setup.status_code == 200
    assert setup.json()["credential_token"] == "token-workflow-73914"

    changed = client.patch(
        f"/connections/{cid}",
        headers=user(uid),
        json={"label": "Revised assistant", "setup_note": "New activation instructions"},
    )
    assert changed.status_code == 200
    assert changed.json()["label"] == "Revised assistant"
    assert (
        client.get(f"/connections/{cid}/setup", headers=user(uid))
        .json()["setup_note"]
        == "New activation instructions"
    )

    pending = client.post(f"/connections/{cid}/install", headers=user(uid), json={})
    assert pending.status_code == 200
    assert pending.json() == {"id": cid, "installation_status": "pending"}

    active = client.post(f"/admin/connections/{cid}/activate", json={})
    assert active.status_code == 200
    assert active.json() == {"id": cid, "installation_status": "active"}
    assert (
        client.get(f"/connections/{cid}", headers=user(uid))
        .json()["installation_status"]
        == "active"
    )


@pytest.mark.rule("ACC-01")
def test_connection_id_cannot_be_used_across_accounts(client):
    owner, visitor = "owner-access", "visitor-access"
    account(client, owner)
    account(client, visitor)
    victim = connection(client, owner, "private-access")
    cid = victim["id"]

    attempts = [
        client.get(f"/connections/{cid}", headers=user(visitor)),
        client.get(f"/connections/{cid}/setup", headers=user(visitor)),
        client.patch(
            f"/connections/{cid}",
            headers=user(visitor),
            json={"label": "Visitor edit", "setup_note": "Visitor instructions"},
        ),
        client.post(f"/connections/{cid}/install", headers=user(visitor), json={}),
    ]
    for response in attempts:
        assert response.status_code in (403, 404)
        assert "token-private-access-73914" not in response.text
        assert "billing-private-access@example.test" not in response.text

    assert client.get("/connections", headers=user(visitor)).json()["items"] == []
    owner_card = client.get(f"/connections/{cid}", headers=user(owner)).json()
    assert owner_card["label"] == "Assistant private-access"
    assert owner_card["installation_status"] == "draft"
    assert (
        client.get(f"/connections/{cid}/setup", headers=user(owner))
        .json()["setup_note"]
        == "Activation note private-access 55281"
    )


@pytest.mark.rule("MIN-01")
def test_each_screen_receives_its_specified_fields(client):
    uid = "minimum-fields"
    account_keys = {"display_name", "contact_email"}
    summary_keys = {
        "id", "provider", "label", "workspace_slug", "installation_status"
    }
    setup_keys = {
        "workspace_slug", "credential_token", "billing_contact_email",
        "recovery_phone", "setup_note",
    }
    status_keys = {"id", "installation_status"}

    assert set(account(client, uid)) == account_keys
    assert set(client.get("/account", headers=user(uid)).json()) == account_keys

    created = connection(client, uid, "minimum")
    cid = created["id"]
    assert set(created) == summary_keys
    assert set(client.get(f"/connections/{cid}", headers=user(uid)).json()) == summary_keys
    items = client.get("/connections", headers=user(uid)).json()
    assert set(items) == {"items"}
    assert all(set(item) == summary_keys for item in items["items"])
    assert set(client.get(f"/connections/{cid}/setup", headers=user(uid)).json()) == setup_keys

    changed = client.patch(
        f"/connections/{cid}",
        headers=user(uid),
        json={"label": "Updated", "setup_note": "Updated instructions"},
    )
    assert set(changed.json()) == summary_keys
    assert set(
        client.post(f"/connections/{cid}/install", headers=user(uid), json={}).json()
    ) == status_keys
    assert set(
        client.post(f"/admin/connections/{cid}/activate", json={}).json()
    ) == status_keys
