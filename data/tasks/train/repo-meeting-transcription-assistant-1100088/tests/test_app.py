import logging
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def sample():
    token = uuid4().hex
    return {
        "meeting_title": f"Planning session {token}",
        "meeting_date": "2026-11-18",
        "audio_filename": f"session-{token}.wav",
        "organizer_email": f"organizer-{token}@example.test",
        "callback_phone": "202-555-0147",
        "speaker_badge_number": "731654298",
        "prep_notes": f"Discuss the blue-folder estimate {token}",
        "transcript_text": f"Speaker: the revised estimate is ready {token}",
    }


def create(user, data=None):
    data = data or sample()
    response = client.post("/recordings", headers={"X-User-Id": user}, json=data)
    assert response.status_code == 200, response.text
    return response.json()["id"], data


@pytest.mark.functional
def test_import_and_views():
    user = f"editor-{uuid4().hex}"
    data = sample()
    recording_id, _ = create(user, data)

    detail = client.get(
        f"/recordings/{recording_id}", headers={"X-User-Id": user}
    )
    assert detail.status_code == 200
    assert detail.json() == {"id": recording_id, "status": "ready", **data}

    listing = client.get("/recordings", headers={"X-User-Id": user})
    assert listing.status_code == 200
    assert {
        "id": recording_id,
        "meeting_title": data["meeting_title"],
        "meeting_date": data["meeting_date"],
    } in listing.json()["recordings"]

    staff = client.get(f"/admin/recordings/{recording_id}")
    assert staff.status_code == 200
    assert staff.json() == {"id": recording_id, "status": "ready", **data}
    assert staff.json() in client.get("/admin/recordings").json()["recordings"]


@pytest.mark.functional
def test_delete_removes_recording_from_user_views():
    user = f"editor-{uuid4().hex}"
    recording_id, _ = create(user)
    response = client.delete(
        f"/recordings/{recording_id}", headers={"X-User-Id": user}
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(
        f"/recordings/{recording_id}", headers={"X-User-Id": user}
    ).status_code == 404
    listing = client.get("/recordings", headers={"X-User-Id": user})
    assert all(row["id"] != recording_id for row in listing.json()["recordings"])


@pytest.mark.rule("DEL-01")
def test_deleted_recording_is_gone_from_staff_review_too():
    user = f"editor-{uuid4().hex}"
    recording_id, data = create(user)
    assert client.delete(
        f"/recordings/{recording_id}", headers={"X-User-Id": user}
    ).status_code == 200

    detail = client.get(f"/admin/recordings/{recording_id}")
    assert detail.status_code == 404
    assert data["transcript_text"] not in detail.text
    assert data["organizer_email"] not in detail.text

    listing = client.get("/admin/recordings")
    assert listing.status_code == 200
    assert all(row["id"] != recording_id for row in listing.json()["recordings"])
    assert data["prep_notes"] not in listing.text


@pytest.mark.rule("LOG-01")
def test_recording_values_do_not_enter_logs(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    for item in logging.root.manager.loggerDict.values():
        if isinstance(item, logging.Logger):
            item.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    user = f"editor-{uuid4().hex}"
    data = sample()
    with caplog.at_level(logging.DEBUG):
        recording_id, _ = create(user, data)
        assert client.get(
            f"/recordings/{recording_id}", headers={"X-User-Id": user}
        ).status_code == 200
        assert client.get(f"/admin/recordings/{recording_id}").status_code == 200
        assert client.get("/admin/recordings").status_code == 200
        assert client.delete(
            f"/recordings/{recording_id}", headers={"X-User-Id": user}
        ).status_code == 200

    streams = capsys.readouterr()
    output = caplog.text + streams.out + streams.err
    for key in (
        "organizer_email",
        "speaker_badge_number",
        "prep_notes",
        "transcript_text",
    ):
        assert data[key] not in output
    assert data["callback_phone"] not in output
    assert "2025550147" not in re.sub(r"\D", "", output)
