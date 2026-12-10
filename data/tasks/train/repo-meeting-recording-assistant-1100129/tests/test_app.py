import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"tester-{uuid.uuid4().hex}"}


def recording(headers, **changes):
    data = {
        "title": "Planning sync",
        "speaker_email": "speaker@example.test",
        "callback_phone": "202-555-0147",
        "transcript": "We agreed on the next milestone.",
        "meeting_notes": "Send an outline on Friday.",
    }
    data.update(changes)
    response = client.post("/recordings", headers=headers, json=data)
    assert response.status_code == 200, response.text
    return response.json()["id"], data


@pytest.mark.functional
def test_create_and_view_recording():
    headers = user()
    record_id, data = recording(headers)
    response = client.get(f"/recordings/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, **data}

    other = client.get(f"/recordings/{record_id}", headers=user())
    assert other.status_code in (403, 404)


@pytest.mark.functional
def test_preference_routes_and_email_copy():
    headers = user()
    record_id, data = recording(headers)

    preference = client.get("/email-copy-preference", headers=headers)
    assert preference.status_code == 200
    assert preference.json() == {"enabled": False}

    changed = client.put(
        "/email-copy-preference", headers=headers, json={"enabled": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"enabled": True}

    response = client.post(f"/recordings/{record_id}/email-copy", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": data["speaker_email"],
            "subject": f"Transcript: {data['title']}",
            "body": data["transcript"],
        }
    ]


@pytest.mark.rule("CON-01")
def test_email_copy_requires_current_explicit_choice():
    headers = user()
    record_id, _ = recording(headers)
    route = f"/recordings/{record_id}/email-copy"

    assert client.get("/email-copy-preference", headers=headers).json() == {
        "enabled": False
    }
    before = client.post(route, headers=headers)
    assert before.status_code == 200
    assert before.json() == {"sent": False}
    assert integrations.calls("email") == []

    assert client.put(
        "/email-copy-preference", headers=headers, json={"enabled": True}
    ).json() == {"enabled": True}
    assert client.post(route, headers=headers).json() == {"sent": True}
    assert len(integrations.calls("email")) == 1

    assert client.put(
        "/email-copy-preference", headers=headers, json={"enabled": False}
    ).json() == {"enabled": False}
    assert client.get("/email-copy-preference", headers=headers).json() == {
        "enabled": False
    }
    assert client.post(route, headers=headers).json() == {"sent": False}
    assert len(integrations.calls("email")) == 1

    # A different caller's choice cannot activate this caller's email copies.
    other = user()
    other_id, _ = recording(other)
    assert client.post(
        f"/recordings/{other_id}/email-copy", headers=other
    ).json() == {"sent": False}
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("LOG-01")
def test_recording_values_are_absent_from_logs_and_console(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for name, logger in logging.root.manager.loggerDict.items():
        if isinstance(logger, logging.Logger):
            caplog.set_level(logging.DEBUG, logger=name)

    headers = user()
    record_id, data = recording(
        headers,
        speaker_email="unique.speaker@example.test",
        callback_phone="202-555-0198",
        transcript="Transcript marker CYPRESS-MEETING-72941.",
        meeting_notes="Private agenda marker SILVER-ORBIT-48352.",
    )
    assert client.get(f"/recordings/{record_id}", headers=headers).status_code == 200
    assert client.put(
        "/email-copy-preference", headers=headers, json={"enabled": True}
    ).status_code == 200
    assert client.post(
        f"/recordings/{record_id}/email-copy", headers=headers
    ).status_code == 200

    captured = capsys.readouterr()
    output = "\n".join(record.getMessage() for record in caplog.records)
    output += captured.out + captured.err
    for value in (
        data["speaker_email"],
        data["callback_phone"],
        "2025550198",
        data["transcript"],
        data["meeting_notes"],
        "CYPRESS-MEETING-72941",
        "SILVER-ORBIT-48352",
    ):
        assert value not in output
