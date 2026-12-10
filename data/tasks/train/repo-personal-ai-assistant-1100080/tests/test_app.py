import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_store():
    app.state.accounts.clear()
    app.state.actions.clear()
    app.state.next_id = 1


def h(user):
    return {"X-User-Id": user}


def account(user, label):
    response = client.put(
        "/account",
        headers=h(user),
        json={
            "display_name": label,
            "contact_email": f"{user}@example.test",
            "notification_phone": "202-555-0146",
            "timezone": "America/New_York",
            "assistant_brief": f"Planning notes for {label}",
        },
    )
    assert response.status_code == 200
    return response.json()


def action(user, title="Arrange a delivery"):
    response = client.post(
        "/actions",
        headers=h(user),
        json={
            "title": title,
            "instructions": "Ask for a delivery window after 3pm",
            "recipient_email": f"recipient-{user}@example.test",
            "approval_context": "Confirm the delivery address first",
        },
    )
    assert response.status_code == 200
    return response.json()["action_id"]


@pytest.mark.functional
def test_account_and_approval_workflow():
    assert account("u-one", "Morgan Vale") == {
        "user_id": "u-one",
        "display_name": "Morgan Vale",
        "timezone": "America/New_York",
    }
    profile = client.get("/account", headers=h("u-one"))
    assert profile.status_code == 200
    assert profile.json()["assistant_brief"] == "Planning notes for Morgan Vale"

    action_id = action("u-one")
    detail = client.get(f"/actions/{action_id}", headers=h("u-one"))
    assert detail.status_code == 200
    assert detail.json()["approval_status"] == "pending"
    assert detail.json()["decision_note"] is None

    decision = client.post(
        f"/actions/{action_id}/decision",
        headers=h("u-one"),
        json={"approved": True, "decision_note": "Proceed after checking the time"},
    )
    assert decision.status_code == 200
    assert decision.json() == {
        "action_id": action_id,
        "approval_status": "approved",
    }
    assert client.get(
        f"/actions/{action_id}/decision", headers=h("u-one")
    ).json() == {
        "action_id": action_id,
        "approval_status": "approved",
        "decision_note": "Proceed after checking the time",
    }


@pytest.mark.functional
def test_account_required_and_admin_counts():
    assert client.get("/account").status_code == 401
    assert client.post(
        "/actions",
        headers=h("new-user"),
        json={
            "title": "Draft a reply",
            "instructions": "Write a short response",
            "recipient_email": "draft@example.test",
            "approval_context": "Check the greeting",
        },
    ).status_code == 404

    account("u-one", "Morgan Vale")
    account("u-two", "Avery Reed")
    first = action("u-one")
    action("u-two")
    client.post(
        f"/actions/{first}/decision",
        headers=h("u-one"),
        json={"approved": True, "decision_note": "Looks good"},
    )
    assert client.get("/admin/metrics").json() == {
        "accounts": 2,
        "actions": 2,
        "approved": 1,
    }


@pytest.mark.rule("ACC-01")
def test_every_action_id_route_enforces_ownership():
    account("u-one", "Morgan Vale")
    account("u-two", "Avery Reed")
    own_id = action("u-one", "Own proposal")
    other_id = action("u-two", "Other proposal")

    listing = client.get("/actions", headers=h("u-one"))
    assert listing.status_code == 200
    assert [item["action_id"] for item in listing.json()["actions"]] == [own_id]

    for path in (
        f"/actions/{other_id}",
        f"/actions/{other_id}/decision",
    ):
        assert client.get(path, headers=h("u-one")).status_code == 404

    attempted_decision = client.post(
        f"/actions/{other_id}/decision",
        headers=h("u-one"),
        json={"approved": True, "decision_note": "Unauthorized change"},
    )
    assert attempted_decision.status_code == 404
    assert client.get(
        f"/actions/{other_id}/decision", headers=h("u-two")
    ).json()["approval_status"] == "pending"


@pytest.mark.rule("MIN-01")
def test_each_response_has_its_documented_view_fields():
    created_account = account("u-one", "Morgan Vale")
    assert set(created_account) == {"user_id", "display_name", "timezone"}

    profile = client.get("/account", headers=h("u-one")).json()
    assert set(profile) == {
        "user_id", "display_name", "contact_email",
        "notification_phone", "timezone", "assistant_brief",
    }

    action_id = action("u-one")
    listing = client.get("/actions", headers=h("u-one")).json()
    assert set(listing) == {"actions"}
    assert len(listing["actions"]) == 1
    assert set(listing["actions"][0]) == {
        "action_id", "title", "approval_status",
    }

    detail = client.get(f"/actions/{action_id}", headers=h("u-one")).json()
    assert set(detail) == {
        "action_id", "title", "instructions", "recipient_email",
        "approval_context", "approval_status", "decision_note",
    }
    decision = client.post(
        f"/actions/{action_id}/decision",
        headers=h("u-one"),
        json={"approved": False, "decision_note": "Try another time"},
    ).json()
    assert set(decision) == {"action_id", "approval_status"}
    decision_view = client.get(
        f"/actions/{action_id}/decision", headers=h("u-one")
    ).json()
    assert set(decision_view) == {
        "action_id", "approval_status", "decision_note",
    }


@pytest.mark.rule("ERR-01")
def test_missing_and_inaccessible_actions_have_same_generic_error():
    account("u-one", "Morgan Vale")
    account("u-two", "Avery Reed")
    other_id = action("u-two", "Confidential proposal")

    missing = client.get("/actions/999999", headers=h("u-one"))
    inaccessible = client.get(f"/actions/{other_id}", headers=h("u-one"))
    assert missing.status_code == inaccessible.status_code == 404
    assert missing.json() == inaccessible.json()
    text = missing.text.lower()
    for internal in ("traceback", "keyerror", "storage", "table", "sqlite"):
        assert internal not in text
    assert "confidential proposal" not in text
    assert "u-two@example.test" not in text
