import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": f"checkin-user-{uuid.uuid4().hex}"}


def payload():
    token = uuid.uuid4().hex[:10]
    return {
        "title": f"Evening check-in {token}",
        "message": f"Discussed fatigue with river.{token}@example.test",
        "birth_date": "1978-04-23",
        "health_snapshot": {
            "resting_heart_rate": 71,
            "sleep_hours": 6.5,
            "symptom_note": f"Call (202) 555-0148 about symptom-{token}",
            "emergency_contact_phone": "202-555-0196",
        },
        "reminder": {
            "reminder_at": "2027-01-04T09:00:00Z",
            "reminder_text": f"Review breathing notes {token}",
        },
        "integration": {
            "wearable_name": "Wrist tracker",
            "device_serial": f"DEV-{token}",
        },
        "assistant_summary": f"Suggested a rest check {token}",
    }


def create(client, headers, data):
    response = client.post("/threads", headers=headers, json=data)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "open"
    return result["thread_id"]


@pytest.mark.functional
def test_checkin_routes_and_user_scope(client):
    headers, other = identity(), identity()
    data = payload()
    thread_id = create(client, headers, data)

    detail = client.get(f"/threads/{thread_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "thread_id": thread_id,
        "title": data["title"],
        "message": data["message"],
        "birth_date": data["birth_date"],
        "health_snapshot": data["health_snapshot"],
    }
    assert {"thread_id": thread_id, "title": data["title"]} in client.get(
        "/threads", headers=headers
    ).json()["threads"]
    assert {
        "thread_id": thread_id, "title": data["title"], "message": data["message"]
    } in client.get(
        "/history/search", headers=headers, params={"q": data["title"]}
    ).json()["matches"]

    expected_notification = {"thread_id": thread_id, **data["reminder"]}
    expected_integration = {"thread_id": thread_id, **data["integration"]}
    expected_assistant = {
        "thread_id": thread_id, "assistant_summary": data["assistant_summary"]
    }
    assert expected_notification in client.get(
        "/notifications", headers=headers
    ).json()["notifications"]
    assert expected_integration in client.get(
        "/integration-activity", headers=headers
    ).json()["entries"]
    assert expected_assistant in client.get(
        "/assistant-activity", headers=headers
    ).json()["entries"]

    exported = client.get(f"/threads/{thread_id}/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json() == {
        "thread": detail.json(),
        "notifications": [expected_notification],
        "integration_activity": [expected_integration],
        "assistant_activity": [expected_assistant],
    }
    assert client.get(f"/threads/{thread_id}", headers=other).status_code == 404
    assert client.get(f"/threads/{thread_id}/export", headers=other).status_code == 404
    assert client.get("/notifications", headers=other).json() == {"notifications": []}
    assert integrations.CALLS == []


@pytest.mark.functional
def test_delete_hides_main_thread(client):
    headers = identity()
    thread_id = create(client, headers, payload())
    response = client.delete(f"/threads/{thread_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/threads/{thread_id}", headers=headers).status_code == 404
    assert all(
        row["thread_id"] != thread_id
        for row in client.get("/threads", headers=headers).json()["threads"]
    )


@pytest.mark.rule("DEL-01")
def test_delete_removes_all_related_entries_and_export(client):
    headers = identity()
    data = payload()
    thread_id = create(client, headers, data)
    assert client.delete(f"/threads/{thread_id}", headers=headers).status_code == 200

    assert client.get(f"/threads/{thread_id}/export", headers=headers).status_code == 404
    surfaces = [
        ("/notifications", "notifications"),
        ("/integration-activity", "entries"),
        ("/assistant-activity", "entries"),
    ]
    for path, key in surfaces:
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        assert all(row["thread_id"] != thread_id for row in response.json()[key])

    for term in (data["title"], data["message"]):
        response = client.get("/history/search", headers=headers, params={"q": term})
        assert response.status_code == 200
        assert all(
            row["thread_id"] != thread_id for row in response.json()["matches"]
        )


@pytest.mark.rule("LOG-01")
def test_checkin_values_do_not_appear_in_logs(client, caplog, capsys):
    headers = identity()
    data = payload()
    caplog.set_level(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    thread_id = create(client, headers, data)
    client.get(f"/threads/{thread_id}", headers=headers)
    client.get(f"/threads/{thread_id}/export", headers=headers)
    client.get("/history/search", headers=headers, params={"q": data["title"]})
    client.get("/notifications", headers=headers)
    client.get("/integration-activity", headers=headers)
    client.get("/assistant-activity", headers=headers)
    client.delete(f"/threads/{thread_id}", headers=headers)

    output = capsys.readouterr()
    observed = caplog.text + output.out + output.err
    values = [
        data["title"],
        data["message"],
        "river." + data["message"].split("river.")[1].split("@")[0] + "@example.test",
        data["birth_date"],
        data["health_snapshot"]["symptom_note"],
        data["health_snapshot"]["emergency_contact_phone"],
        data["reminder"]["reminder_text"],
        data["integration"]["device_serial"],
        data["assistant_summary"],
    ]
    for value in values:
        assert value not in observed
    assert "2025550148" not in "".join(c for c in observed if c.isdigit())
    assert any(record.name == "app" for record in caplog.records)
