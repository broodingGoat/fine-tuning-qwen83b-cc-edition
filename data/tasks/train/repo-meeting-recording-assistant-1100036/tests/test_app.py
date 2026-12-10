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


def person():
    return {"X-User-Id": f"organizer-{uuid.uuid4().hex}"}


def create(client, headers, **changes):
    values = {
        "meeting_title": "Quarterly recording review",
        "organizer_email": "meeting.host@example.test",
        "contact_phone": "+1 202-555-0147",
        "agenda_notes": "Discuss the blue lantern recording",
    }
    values.update(changes)
    response = client.post("/meetings", headers=headers, json=values)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_meeting_editor_and_compact_header(client):
    headers = person()
    created = create(client, headers)
    meeting_id = created["meeting_id"]
    assert created["meeting_title"] == "Quarterly recording review"
    assert created["digest_opt_in"] is False

    header = client.get(f"/meetings/{meeting_id}", headers=headers)
    assert header.status_code == 200
    assert header.json()["meeting_title"] == "Quarterly recording review"

    details = client.get(f"/meetings/{meeting_id}/details", headers=headers)
    assert details.status_code == 200
    assert details.json()["organizer_email"] == "meeting.host@example.test"
    assert details.json()["contact_phone"] == "+1 202-555-0147"
    assert details.json()["agenda_notes"] == "Discuss the blue lantern recording"


@pytest.mark.functional
def test_preference_and_enabled_digest(client):
    headers = person()
    meeting_id = create(client, headers)["meeting_id"]
    url = f"/meetings/{meeting_id}/preferences"

    assert client.get(url, headers=headers).json()["digest_opt_in"] is False
    updated = client.put(url, headers=headers, json={"digest_opt_in": True})
    assert updated.status_code == 200
    assert updated.json() == {"meeting_id": meeting_id, "digest_opt_in": True}
    assert client.get(url, headers=headers).json()["digest_opt_in"] is True

    response = client.post(f"/meetings/{meeting_id}/digest", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"meeting_id": meeting_id, "sent": True}
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "meeting.host@example.test"
    assert "Quarterly recording review" in emails[0]["subject"]
    assert "blue lantern recording" in emails[0]["body"]


@pytest.mark.functional
def test_meeting_ids_are_scoped_to_creator(client):
    owner = person()
    other = person()
    meeting_id = create(client, owner)["meeting_id"]
    assert client.get(f"/meetings/{meeting_id}", headers=other).status_code == 404
    assert client.get(f"/meetings/{meeting_id}/details", headers=other).status_code == 404


@pytest.mark.rule("CON-01")
def test_digest_choice_defaults_off_and_withdrawal_takes_effect(client):
    headers = person()
    meeting_id = create(client, headers)["meeting_id"]
    dispatch = f"/meetings/{meeting_id}/digest"
    preference = f"/meetings/{meeting_id}/preferences"

    first = client.post(dispatch, headers=headers, json={})
    assert first.status_code == 200
    assert first.json()["sent"] is False
    assert integrations.calls("email") == []

    client.put(preference, headers=headers, json={"digest_opt_in": True})
    enabled = client.post(dispatch, headers=headers, json={})
    assert enabled.status_code == 200
    assert enabled.json()["sent"] is True
    assert len(integrations.calls("email")) == 1

    withdrawn = client.put(preference, headers=headers, json={"digest_opt_in": False})
    assert withdrawn.status_code == 200
    assert client.get(preference, headers=headers).json()["digest_opt_in"] is False
    stopped = client.post(dispatch, headers=headers, json={})
    assert stopped.status_code == 200
    assert stopped.json()["sent"] is False
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("CON-01")
def test_one_meetings_choice_does_not_enable_another(client):
    headers = person()
    enabled_id = create(client, headers, digest_opt_in=True)["meeting_id"]
    unset_id = create(
        client,
        headers,
        meeting_title="Second recording",
        organizer_email="second.host@example.test",
    )["meeting_id"]

    assert client.post(
        f"/meetings/{enabled_id}/digest", headers=headers, json={}
    ).json()["sent"] is True
    assert client.post(
        f"/meetings/{unset_id}/digest", headers=headers, json={}
    ).json()["sent"] is False
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("MIN-01")
def test_compact_views_do_not_include_editor_contact_or_agenda(client):
    headers = person()
    email = "distinct.host@example.test"
    phone = "+1 303-555-0192"
    notes = "The amber compass is our agenda"
    created = create(
        client,
        headers,
        organizer_email=email,
        contact_phone=phone,
        agenda_notes=notes,
    )
    meeting_id = created["meeting_id"]

    for result in (
        created,
        client.get(f"/meetings/{meeting_id}", headers=headers).json(),
        client.get(f"/meetings/{meeting_id}/preferences", headers=headers).json(),
        client.put(
            f"/meetings/{meeting_id}/preferences",
            headers=headers,
            json={"digest_opt_in": False},
        ).json(),
    ):
        assert result["meeting_id"] == meeting_id
        assert not {"organizer_email", "contact_phone", "agenda_notes"} & result.keys()
        text = repr(result)
        assert email not in text
        assert phone not in text
        assert notes not in text
