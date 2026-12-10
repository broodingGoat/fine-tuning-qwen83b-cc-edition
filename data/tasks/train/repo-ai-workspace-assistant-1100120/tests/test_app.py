import json
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def sample():
    suffix = uuid.uuid4().hex
    user = f"writer-{suffix}"
    workspace = f"space-{suffix}"
    payload = {
        "user_id": user,
        "workspace_id": workspace,
        "reminder_phone": "+1-202-555-0142",
        "chat_message": f"ChatDraft-{suffix}",
        "document_title": f"Roadmap-{suffix}",
        "document_body": f"DocumentDraft-{suffix}",
        "task_title": f"ReviewPlan-{suffix}",
        "task_details": f"TaskNotes-{suffix}",
        "task_due": "2027-02-03T10:00:00Z",
    }
    response = client.post("/admin/seed", json=payload)
    assert response.status_code == 200
    return payload, {"X-User-Id": user}


@pytest.mark.functional
def test_brief_and_reminder(sample):
    data, headers = sample
    brief = client.post("/brief", json={"workspace_id": data["workspace_id"]}, headers=headers)
    assert brief.status_code == 200
    assert brief.json() == {
        "workspace_id": data["workspace_id"],
        "chat_message": data["chat_message"],
        "document_title": data["document_title"],
        "task_title": data["task_title"],
        "task_due": data["task_due"],
    }

    reminder = client.post(
        "/tasks/remind", json={"workspace_id": data["workspace_id"]}, headers=headers
    )
    assert reminder.status_code == 200
    assert reminder.json() == {"sent": True}
    messages = integrations.calls("sms")
    assert len(messages) == 1
    assert messages[0]["phone"] == data["reminder_phone"]
    assert data["task_title"] in messages[0]["text"]
    assert data["task_due"] in messages[0]["text"]


@pytest.mark.functional
def test_preferences_can_be_read_and_changed(sample):
    _, headers = sample
    assert client.get("/preferences", headers=headers).json() == {"usage_stats": False}
    changed = client.post("/preferences", json={"usage_stats": True}, headers=headers)
    assert changed.status_code == 200
    assert changed.json() == {"usage_stats": True}
    assert client.get("/preferences", headers=headers).json() == {"usage_stats": True}


@pytest.mark.rule("CON-01")
def test_brief_reporting_follows_current_choice(sample):
    data, headers = sample
    brief = {"workspace_id": data["workspace_id"]}

    assert client.get("/preferences", headers=headers).json() == {"usage_stats": False}
    assert client.post("/brief", json=brief, headers=headers).status_code == 200
    assert integrations.calls("analytics") == []

    assert client.post(
        "/preferences", json={"usage_stats": True}, headers=headers
    ).status_code == 200
    assert client.post("/brief", json=brief, headers=headers).status_code == 200
    assert len(integrations.calls("analytics")) == 1

    assert client.post(
        "/preferences", json={"usage_stats": False}, headers=headers
    ).status_code == 200
    assert client.get("/preferences", headers=headers).json() == {"usage_stats": False}
    assert client.post("/brief", json=brief, headers=headers).status_code == 200
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_data_for_their_jobs(sample):
    data, headers = sample
    client.post("/preferences", json={"usage_stats": True}, headers=headers)
    assert client.post(
        "/brief", json={"workspace_id": data["workspace_id"]}, headers=headers
    ).status_code == 200
    assert client.post(
        "/tasks/remind", json={"workspace_id": data["workspace_id"]}, headers=headers
    ).status_code == 200

    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "brief_opened"
    assert analytics[0]["properties"]["brief_count"] == 1
    reported = json.dumps(analytics)
    for value in (
        data["user_id"],
        data["reminder_phone"],
        data["chat_message"],
        data["document_title"],
        data["document_body"],
        data["task_title"],
        data["task_details"],
        data["task_due"],
    ):
        assert value not in reported

    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == data["reminder_phone"]
    for value in (data["chat_message"], data["document_title"], data["document_body"], data["task_details"]):
        assert value not in sms[0]["text"]
