import itertools

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)
users = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": f"workspace-user-{next(users)}"}


def draft(headers, *, label="Weekend plans", subject="Checking in", body="A message draft"):
    response = client.post(
        "/messages",
        headers=headers,
        json={"recipient_label": label, "subject": subject, "body": body},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_account_and_draft_workflow():
    headers = identity()
    details = {
        "display_name": "Example Writer",
        "recovery_email": "writer@example.test",
        "mobile_phone": "202-555-0142",
    }
    response = client.put("/account", headers=headers, json=details)
    assert response.status_code == 200
    assert response.json() == details
    assert client.get("/account", headers=headers).json() == details

    created = draft(
        headers,
        label="Alex",
        subject="Travel plans",
        body="Meet at the station on Saturday afternoon.",
    )
    message_id = created["id"]
    assert created == {
        "id": message_id,
        "recipient_label": "Alex",
        "subject": "Travel plans",
        "body": "Meet at the station on Saturday afternoon.",
    }
    assert client.get(f"/messages/{message_id}", headers=headers).json() == created
    assert client.get("/messages", headers=headers).json() == {
        "messages": [
            {"id": message_id, "recipient_label": "Alex", "subject": "Travel plans"}
        ]
    }
    assert client.get(f"/messages/{message_id}/preview", headers=headers).json() == {
        "id": message_id,
        "recipient_label": "Alex",
        "subject": "Travel plans",
        "snippet": created["body"][:40],
    }

    changed = client.patch(
        f"/messages/{message_id}",
        headers=headers,
        json={"subject": "New plans", "body": "Let's meet on Sunday instead."},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": message_id,
        "recipient_label": "Alex",
        "subject": "New plans",
        "body": "Let's meet on Sunday instead.",
    }


@pytest.mark.functional
def test_separate_workspaces_and_missing_header():
    first, second = identity(), identity()
    draft(first, subject="First workspace")
    draft(second, subject="Second workspace")
    assert [item["subject"] for item in client.get("/messages", headers=first).json()["messages"]] == [
        "First workspace"
    ]
    assert [item["subject"] for item in client.get("/messages", headers=second).json()["messages"]] == [
        "Second workspace"
    ]
    assert client.get("/messages").status_code == 401


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_reach_draft_through_any_id_route():
    owner, visitor = identity(), identity()
    original = draft(
        owner,
        label="Recipient",
        subject="Draft subject",
        body="Only the draft owner should see this sentence.",
    )
    message_id = original["id"]

    for path in (f"/messages/{message_id}", f"/messages/{message_id}/preview"):
        response = client.get(path, headers=visitor)
        assert response.status_code == 404
        assert "Draft subject" not in response.text
        assert "Only the draft owner" not in response.text

    response = client.patch(
        f"/messages/{message_id}",
        headers=visitor,
        json={"subject": "Changed by visitor", "body": "Changed by visitor"},
    )
    assert response.status_code == 404
    assert client.get(f"/messages/{message_id}", headers=owner).json() == original
    assert client.get("/messages", headers=visitor).json() == {"messages": []}


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_bad_identifiers_or_request_contents():
    headers = identity()
    marker = "error-canary@example.test"
    for suffix in ("", "/preview"):
        response = client.get(f"/messages/{marker}{suffix}", headers=headers)
        assert response.status_code in (400, 404, 422)
        assert marker not in response.text
        assert "Traceback" not in response.text

    response = client.post(
        "/messages",
        headers={**headers, "Content-Type": "application/json"},
        content='{"recipient_label": "error-canary@example.test", broken',
    )
    assert response.status_code in (400, 422)
    assert marker not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("ERR-01")
def test_missing_and_inaccessible_drafts_have_indistinguishable_errors():
    owner, visitor = identity(), identity()
    message_id = draft(owner, subject="Unlisted subject")["id"]
    inaccessible = client.get(f"/messages/{message_id}", headers=visitor)
    absent = client.get("/messages/999999999999", headers=visitor)
    assert inaccessible.status_code == absent.status_code == 404
    assert inaccessible.json() == absent.json()
    assert "Unlisted subject" not in inaccessible.text
