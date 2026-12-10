import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def recording(**changes):
    data = {
        "title": "Quarterly planning",
        "transcript": "We agreed to meet next Thursday.",
        "attendee_email": "speaker@example.test",
        "dial_in_phone": "202-555-0147",
        "meeting_date": "2031-04-17",
        "meeting_reference": "MEET-7142",
        "recording_url": "https://recordings.example.test/r/7142",
        "duration_seconds": 840,
    }
    data.update(changes)
    return data


@pytest.mark.functional
def test_create_view_and_edit_recording():
    headers = user()
    original = recording()
    created = client.post("/recordings", headers=headers, json=original)
    assert created.status_code == 200
    rid = created.json()["id"]
    assert created.json() == {"id": rid, "title": original["title"]}

    viewed = client.get(f"/recordings/{rid}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": rid, **original}

    edited = client.patch(
        f"/recordings/{rid}",
        headers=headers,
        json={"title": "Revised planning", "duration_seconds": 900},
    )
    assert edited.status_code == 200
    assert edited.json() == {
        "id": rid,
        "title": "Revised planning",
        "meeting_date": original["meeting_date"],
        "duration_seconds": 900,
    }
    assert client.get(f"/recordings/{rid}", headers=headers).json() == {
        "id": rid,
        **original,
        "title": "Revised planning",
        "duration_seconds": 900,
    }


@pytest.mark.functional
def test_recording_ids_are_scoped_to_caller():
    owner = user()
    other = user()
    rid = client.post("/recordings", headers=owner, json=recording()).json()["id"]
    assert client.get(f"/recordings/{rid}", headers=other).status_code == 404
    assert client.patch(
        f"/recordings/{rid}", headers=other, json={"title": "Changed"}
    ).status_code == 404
    assert client.get(f"/recordings/{rid}", headers=owner).json()["title"] == (
        "Quarterly planning"
    )


@pytest.mark.rule("LOG-01")
def test_recording_values_are_absent_from_event_logs(caplog, capsys):
    for logger in [logging.getLogger(), *(
        item for item in logging.Logger.manager.loggerDict.values()
        if isinstance(item, logging.Logger)
    )]:
        logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    headers = user()
    data = recording(
        title="Orchid agenda canary",
        transcript="Transcript canary: amber satellites convened.",
        attendee_email="orchid.speaker@example.test",
        dial_in_phone="202-555-0198",
        meeting_date="2032-09-23",
        meeting_reference="SESSION-CANARY-65832",
        recording_url="https://recordings.example.test/private/orchid-canary",
    )
    rid = client.post("/recordings", headers=headers, json=data).json()["id"]
    assert client.get(f"/recordings/{rid}", headers=headers).status_code == 200
    assert client.patch(
        f"/recordings/{rid}",
        headers=headers,
        json={"title": "Updated orchid agenda canary",
              "transcript": "Updated transcript canary: violet satellites."},
    ).status_code == 200

    output = capsys.readouterr()
    emitted = caplog.text + output.out + output.err
    for value in [
        data["title"], data["transcript"], data["attendee_email"],
        data["dial_in_phone"], data["meeting_date"], data["meeting_reference"],
        data["recording_url"], "Updated orchid agenda canary",
        "Updated transcript canary: violet satellites.",
    ]:
        assert value not in emitted


@pytest.mark.rule("ERR-01")
def test_bad_inputs_do_not_appear_in_error_responses():
    headers = user()
    data = recording(title={"unexpected": "TITLE-ERROR-CANARY-761"})
    response = client.post("/recordings", headers=headers, json=data)
    assert response.status_code == 422
    assert "TITLE-ERROR-CANARY-761" not in response.text

    rid = client.post("/recordings", headers=headers, json=recording()).json()["id"]
    response = client.patch(
        f"/recordings/{rid}",
        headers=headers,
        json={"transcript": {"unexpected": "TRANSCRIPT-ERROR-CANARY-842"}},
    )
    assert response.status_code == 422
    assert "TRANSCRIPT-ERROR-CANARY-842" not in response.text

    response = client.get("/recordings/INVALID-ID-CANARY-936", headers=headers)
    assert response.status_code == 422
    assert "INVALID-ID-CANARY-936" not in response.text


@pytest.mark.rule("ERR-01")
def test_missing_record_error_does_not_echo_other_record_contents():
    headers = user()
    client.post(
        "/recordings",
        headers=headers,
        json=recording(transcript="Unrelated transcript canary: silver moon."),
    )
    response = client.get("/recordings/999999999", headers=headers)
    assert response.status_code == 404
    assert "Unrelated transcript canary: silver moon." not in response.text
