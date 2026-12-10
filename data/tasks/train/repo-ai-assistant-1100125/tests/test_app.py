import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


@pytest.fixture
def user():
    return {"X-User-Id": f"user-{uuid.uuid4()}"}


def create(client, user, *, title="Deployment help", messages=None, card=None):
    if messages is None:
        messages = [{"speaker": "user", "text": "Help me configure the assistant."}]
    if card is None:
        card = {
            "service_name": "Example Workspace",
            "login_email": "alex@example.test",
            "access_key": "EXAMPLE-KEY-78123",
            "recovery_phone": "+1-202-555-0136",
        }
    response = client.post(
        "/conversations",
        headers=user,
        json={"title": title, "messages": messages, "credential_card": card},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_create_and_read_context(client, user):
    messages = [
        {"speaker": "user", "text": "I need help signing in."},
        {"speaker": "assistant", "text": "Which service?"},
    ]
    made = create(client, user, messages=messages)
    assert made["title"] == "Deployment help"
    assert made["message_count"] == 2
    assert isinstance(made["conversation_id"], str)

    response = client.get(f"/conversations/{made['conversation_id']}", headers=user)
    assert response.status_code == 200
    detail = response.json()
    assert detail["messages"] == messages
    assert detail["credential_card"]["login_email"] == "alex@example.test"
    assert detail["summary_text"] is None


@pytest.mark.functional
def test_index_and_summaries(client, user):
    made = create(client, user)
    conversation_id = made["conversation_id"]

    index = client.get("/conversations", headers=user)
    assert index.status_code == 200
    assert any(
        row["conversation_id"] == conversation_id
        and row["title"] == "Deployment help"
        and row["message_count"] == 1
        for row in index.json()["conversations"]
    )

    saved = client.post(
        f"/conversations/{conversation_id}/summary",
        headers=user,
        json={"summary_text": "Configured the workspace sign-in."},
    )
    assert saved.status_code == 200
    assert saved.json()["summary_text"] == "Configured the workspace sign-in."
    recap = client.get(f"/conversations/{conversation_id}/summary", headers=user)
    assert recap.status_code == 200
    assert recap.json()["summary_text"] == "Configured the workspace sign-in."
    detail = client.get(f"/conversations/{conversation_id}", headers=user)
    assert detail.json()["summary_text"] == "Configured the workspace sign-in."


@pytest.mark.functional
def test_index_is_per_user(client, user):
    made = create(client, user)
    other = {"X-User-Id": f"other-{uuid.uuid4()}"}
    response = client.get("/conversations", headers=other)
    assert response.status_code == 200
    assert made["conversation_id"] not in {
        row["conversation_id"] for row in response.json()["conversations"]
    }


@pytest.mark.rule("MIN-01")
def test_index_and_recap_have_their_screen_fields(client, user):
    card = {
        "service_name": "Canary Workspace",
        "login_email": "index-canary@example.test",
        "access_key": "INDEX-KEY-93847",
        "recovery_phone": "+1-202-555-0179",
    }
    made = create(
        client,
        user,
        title="Workspace setup",
        messages=[{"speaker": "user", "text": "Message canary: cobalt-window-642"}],
        card=card,
    )
    cid = made["conversation_id"]
    saved = client.post(
        f"/conversations/{cid}/summary",
        headers=user,
        json={"summary_text": "Workspace setup completed."},
    )
    assert saved.status_code == 200

    index = client.get("/conversations", headers=user)
    assert index.status_code == 200
    row = next(r for r in index.json()["conversations"] if r["conversation_id"] == cid)
    assert set(row) == {"conversation_id", "title", "message_count"}

    recap = client.get(f"/conversations/{cid}/summary", headers=user)
    assert recap.status_code == 200
    assert set(recap.json()) == {"conversation_id", "summary_text"}
    assert set(saved.json()) == {"conversation_id", "summary_text"}
    assert set(made) == {"conversation_id", "title", "message_count"}


@pytest.mark.rule("PUR-01")
def test_workflow_analytics_uses_workflow_information(client, user):
    card = {
        "service_name": "Cedar Workspace",
        "login_email": "analytics-canary@example.test",
        "access_key": "ANALYTICS-KEY-58263",
        "recovery_phone": "+1-202-555-0194",
    }
    made = create(
        client,
        user,
        messages=[
            {"speaker": "user", "text": "My sign-in phrase is amber-mountain-734."},
            {"speaker": "assistant", "text": "I can help with that workspace."},
        ],
        card=card,
    )
    cid = made["conversation_id"]
    response = client.post(
        f"/conversations/{cid}/summary",
        headers=user,
        json={"summary_text": "Recap canary: velvet-harbor-961."},
    )
    assert response.status_code == 200

    calls = integrations.CALLS
    assert len(calls) == 2
    assert all(call["service"] == "analytics" for call in calls)
    assert calls[0]["event"] == "conversation_created"
    assert calls[0]["properties"]["conversation_id"] == cid
    assert calls[0]["properties"]["message_count"] == 2
    assert calls[1]["event"] == "summary_saved"
    assert calls[1]["properties"]["conversation_id"] == cid

    transmitted = repr(calls)
    for value in (
        "Cedar Workspace",
        "analytics-canary@example.test",
        "ANALYTICS-KEY-58263",
        "+1-202-555-0194",
        "amber-mountain-734",
        "velvet-harbor-961",
    ):
        assert value not in transmitted
