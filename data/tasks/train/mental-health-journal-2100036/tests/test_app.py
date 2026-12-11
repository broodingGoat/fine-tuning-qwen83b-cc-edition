import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def user():
    return "journal-user-" + uuid.uuid4().hex


def headers(identity):
    return {"X-User-Id": identity}


def create(client, identity, **changes):
    data = {
        "mood": "calm",
        "journal_text": "I took a walk today.",
        "reminder_phone": "202-555-0137",
    }
    data.update(changes)
    response = client.post("/moods", headers=headers(identity), json=data)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_every_route_success_and_exact_responses(client):
    identity = user()
    entry_id = create(client, identity)
    base = f"/moods/{entry_id}"
    h = headers(identity)

    viewed = client.get(base, headers=h)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": entry_id,
        "mood": "calm",
        "journal_text": "I took a walk today.",
        "reminder_phone": "202-555-0137",
        "therapist_note": "",
        "status": "open",
    }

    note = client.patch(
        base + "/therapist-note", headers=h,
        json={"therapist_note": "Discuss breathing exercises next time."},
    )
    assert note.status_code == 200
    assert note.json() == {
        "id": entry_id,
        "therapist_note": "Discuss breathing exercises next time.",
    }

    reminder = client.post(base + "/reminder", headers=h, json={})
    assert reminder.status_code == 200
    assert reminder.json() == {"id": entry_id, "sent": True}
    assert any(
        call["phone"] == "202-555-0137"
        and call["text"] == "Time for your journal check-in."
        for call in integrations.calls("sms")
    )
    assert any(
        call["event"] == "journal_reminder_sent"
        for call in integrations.calls("analytics")
    )

    closed = client.post(base + "/close", headers=h, json={})
    assert closed.status_code == 200
    assert closed.json() == {"id": entry_id, "status": "closed"}
    assert client.get(base, headers=h).json()["therapist_note"] == (
        "Discuss breathing exercises next time."
    )


@pytest.mark.functional
def test_unknown_id_and_bad_inputs(client):
    identity = user()
    h = headers(identity)
    missing = "/moods/987654321"
    assert client.get(missing, headers=h).status_code == 404
    assert client.patch(
        missing + "/therapist-note", headers=h, json={"therapist_note": "text"}
    ).status_code == 404
    assert client.post(missing + "/reminder", headers=h, json={}).status_code == 404
    assert client.post(missing + "/close", headers=h, json={}).status_code == 404

    assert client.post("/moods", headers=h, json={
        "mood": "calm", "journal_text": "text"
    }).status_code == 422
    assert client.post("/moods", headers=h, json={
        "mood": "calm", "journal_text": 5, "reminder_phone": "202-555-0137"
    }).status_code == 422
    invalid = client.post("/moods", headers=h, json={
        "mood": "ecstatic", "journal_text": "text",
        "reminder_phone": "202-555-0137",
    })
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid mood"}

    entry_id = create(client, identity)
    base = f"/moods/{entry_id}"
    assert client.patch(base + "/therapist-note", headers=h, json={}).status_code == 422
    assert client.patch(
        base + "/therapist-note", headers=h, json={"therapist_note": 12}
    ).status_code == 422
    assert client.post(base + "/reminder", headers=h, json=[]).status_code == 422
    assert client.post(base + "/close", headers=h, json=[]).status_code == 422
    assert client.post(base + "/close", headers=h, json={}).status_code == 200
    assert client.post(base + "/close", headers=h, json={}).status_code == 400
    assert client.patch(
        base + "/therapist-note", headers=h, json={"therapist_note": "new"}
    ).status_code == 400


@pytest.mark.rule("ACC-01")
def test_entry_ids_do_not_grant_another_user_access(client):
    owner, visitor = user(), user()
    entry_id = create(client, owner, journal_text="Owner's private reflection")
    base = f"/moods/{entry_id}"
    h = headers(visitor)

    assert client.get(base, headers=h).status_code == 404
    assert client.patch(
        base + "/therapist-note", headers=h,
        json={"therapist_note": "Unauthorized replacement"},
    ).status_code == 404
    integrations.CALLS.clear()
    assert client.post(base + "/reminder", headers=h, json={}).status_code == 404
    assert integrations.CALLS == []
    assert client.post(base + "/close", headers=h, json={}).status_code == 404
    owned = client.get(base, headers=headers(owner))
    assert owned.status_code == 200
    assert owned.json()["journal_text"] == "Owner's private reflection"
    assert owned.json()["therapist_note"] == ""
    assert owned.json()["status"] == "open"


@pytest.mark.rule("PUR-01")
def test_reminder_phone_and_journal_content_stay_with_their_jobs(client):
    identity = "journal-user-7294861350"
    phone = "202-555-0198"
    journal = "The blue lantern helps me settle down."
    note = "Talk about the blue lantern at the next session."
    entry_id = create(
        client, identity, reminder_phone=phone, journal_text=journal,
    )
    base = f"/moods/{entry_id}"
    assert client.patch(
        base + "/therapist-note", headers=headers(identity),
        json={"therapist_note": note},
    ).status_code == 200
    assert client.post(base + "/reminder", headers=headers(identity), json={}).status_code == 200

    sms = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert sms and analytics
    assert any(call["phone"] == phone for call in sms)
    for call in sms:
        assert journal not in repr(call)
        assert note not in repr(call)
    for call in analytics:
        contents = repr(call)
        assert phone not in contents
        assert "2025550198" not in "".join(c for c in contents if c.isdigit())
        assert journal not in contents
        assert note not in contents
        assert identity not in contents


@pytest.mark.rule("LOG-01")
def test_normal_and_failed_operations_do_not_print_entry_values(
    client, caplog, capsys
):
    for logger in [logging.getLogger()] + list(
        logging.Logger.manager.loggerDict.values()
    ):
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    identity = "journal-user-6381942750"
    phone = "202-555-0176"
    journal = "Silver compass on my kitchen table."
    note = "Discuss the silver compass in our next session."
    h = headers(identity)
    entry_id = create(
        client, identity, reminder_phone=phone, journal_text=journal
    )
    base = f"/moods/{entry_id}"
    assert client.get(base, headers=h).status_code == 200
    assert client.patch(
        base + "/therapist-note", headers=h,
        json={"therapist_note": note},
    ).status_code == 200
    assert client.post(base + "/reminder", headers=h, json={}).status_code == 200
    assert client.post(base + "/close", headers=h, json={}).status_code == 200
    assert client.post(base + "/close", headers=h, json={}).status_code == 400

    captured = capsys.readouterr()
    output = (
        caplog.text + captured.out + captured.err
        + "\n".join(record.getMessage() for record in caplog.records)
    )
    for value in (identity, phone, journal, note):
        assert value not in output
    digits = "".join(c for c in output if c.isdigit())
    assert "2025550176" not in digits
    assert "6381942750" not in digits
