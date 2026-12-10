import logging
import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def member(client, status="active", label="writer"):
    token = uuid.uuid4().hex
    member_id = f"{label}-{token}"
    response = client.post(
        "/admin/members",
        json={
            "member_id": member_id,
            "display_name": f"{label} {token}",
            "email": f"{label}-{token}@example.test",
            "phone": "202-555-0142",
            "status": status,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"member_id": member_id, "status": status}
    return member_id


def headers(member_id):
    return {"X-User-Id": member_id}


def make_note(client, owner, title="Planning", body="Discuss the draft"):
    response = client.post(
        "/notes", headers=headers(owner), json={"title": title, "body": body}
    )
    assert response.status_code == 200, response.text
    return response.json()


def make_attachment(client, owner, note_id, filename="outline.txt"):
    response = client.post(
        f"/notes/{note_id}/attachments",
        headers=headers(owner),
        json={"filename": filename, "caption": "First outline", "content": "Draft text"},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_collaborative_note_workflow(client):
    owner = member(client)
    reader = member(client, label="reader")
    outsider = member(client, label="outsider")
    note = make_note(client, owner)

    assert note == {
        "note_id": note["note_id"],
        "owner_id": owner,
        "title": "Planning",
        "body": "Discuss the draft",
        "shared_with": [],
        "attachments": [],
    }
    note_id = note["note_id"]

    updated = client.patch(
        f"/notes/{note_id}",
        headers=headers(owner),
        json={"title": "Revised plan", "body": "Discuss the revision"},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Revised plan"

    attachment = make_attachment(client, owner, note_id)
    assert attachment == {
        "attachment_id": attachment["attachment_id"],
        "note_id": note_id,
        "filename": "outline.txt",
        "caption": "First outline",
        "content": "Draft text",
    }

    shared = client.post(
        f"/notes/{note_id}/shares",
        headers=headers(owner),
        json={"member_id": reader},
    )
    assert shared.status_code == 200
    assert shared.json() == {"note_id": note_id, "shared_with": [reader]}
    again = client.post(
        f"/notes/{note_id}/shares",
        headers=headers(owner),
        json={"member_id": reader},
    )
    assert again.status_code == 200
    assert again.json()["shared_with"] == [reader]

    view = client.get(f"/notes/{note_id}", headers=headers(reader))
    assert view.status_code == 200
    assert view.json()["body"] == "Discuss the revision"
    assert view.json()["attachments"] == [
        {
            "attachment_id": attachment["attachment_id"],
            "filename": "outline.txt",
            "caption": "First outline",
        }
    ]
    assert client.get(
        f"/attachments/{attachment['attachment_id']}", headers=headers(reader)
    ).json() == attachment

    listed = client.get("/notes", headers=headers(reader))
    assert listed.status_code == 200
    assert [n["note_id"] for n in listed.json()["notes"]] == [note_id]
    assert client.get("/notes", headers=headers(outsider)).json() == {"notes": []}


@pytest.mark.functional
def test_membership_and_missing_inputs(client):
    owner = member(client)
    paused = member(client, status="paused", label="paused")
    note = make_note(client, owner)

    assert client.post("/notes", json={"title": "No header", "body": "Text"}).status_code in (401, 403)
    assert client.get(f"/notes/{note['note_id']}", headers=headers(paused)).status_code in (403, 404)
    assert client.post(
        "/notes", headers=headers(paused), json={"title": "Draft", "body": "Text"}
    ).status_code in (403, 404)
    assert client.get(
        "/notes", headers=headers("unknown-member")
    ).status_code in (401, 403, 404)
    assert client.post(
        f"/notes/{note['note_id']}/shares",
        headers=headers(owner),
        json={"member_id": paused},
    ).status_code in (400, 403, 404, 422)
    assert client.post(
        "/admin/members",
        json={
            "member_id": "invalid-status",
            "display_name": "Example",
            "email": "example@example.test",
            "phone": "202-555-0199",
            "status": "expired",
        },
    ).status_code in (400, 422)


@pytest.mark.rule("ACC-01")
def test_other_members_cannot_reach_owned_records_by_any_id_route(client):
    owner = member(client)
    stranger = member(client, label="stranger")
    note = make_note(client, owner, body="Owner-only meeting details")
    attachment = make_attachment(client, owner, note["note_id"], "owner-outline.txt")
    note_id = note["note_id"]
    attachment_id = attachment["attachment_id"]

    attempts = [
        client.get(f"/notes/{note_id}", headers=headers(stranger)),
        client.get(f"/attachments/{attachment_id}", headers=headers(stranger)),
        client.patch(
            f"/notes/{note_id}",
            headers=headers(stranger),
            json={"title": "Changed", "body": "Changed"},
        ),
        client.post(
            f"/notes/{note_id}/attachments",
            headers=headers(stranger),
            json={"filename": "insert.txt", "caption": "Insert", "content": "Insert"},
        ),
        client.post(
            f"/notes/{note_id}/shares",
            headers=headers(stranger),
            json={"member_id": stranger},
        ),
    ]
    for response in attempts:
        assert response.status_code in (403, 404), response.text
        assert "Owner-only meeting details" not in response.text
        assert "Draft text" not in response.text

    original = client.get(f"/notes/{note_id}", headers=headers(owner)).json()
    assert original["body"] == "Owner-only meeting details"
    assert original["shared_with"] == []
    assert len(original["attachments"]) == 1


@pytest.mark.rule("ACC-01")
def test_shared_reader_cannot_change_owners_note(client):
    owner = member(client)
    reader = member(client, label="reader")
    note = make_note(client, owner)
    note_id = note["note_id"]
    assert client.post(
        f"/notes/{note_id}/shares",
        headers=headers(owner),
        json={"member_id": reader},
    ).status_code == 200

    assert client.get(f"/notes/{note_id}", headers=headers(reader)).status_code == 200
    assert client.patch(
        f"/notes/{note_id}",
        headers=headers(reader),
        json={"title": "Overwritten", "body": "Overwritten"},
    ).status_code in (403, 404)
    assert client.post(
        f"/notes/{note_id}/attachments",
        headers=headers(reader),
        json={"filename": "new.txt", "caption": "New", "content": "New"},
    ).status_code in (403, 404)
    assert client.post(
        f"/notes/{note_id}/shares",
        headers=headers(reader),
        json={"member_id": reader},
    ).status_code in (403, 404)


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_member_or_note_values(client, caplog, capsys):
    for logger in [logging.getLogger(), *logging.Logger.manager.loggerDict.values()]:
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    token = uuid.uuid4().hex
    owner_id = f"member-{token}"
    reader_id = f"reader-{token}"
    values = [
        owner_id,
        reader_id,
        f"Name-{token}",
        f"reader-name-{token}",
        f"author-{token}@example.test",
        f"reader-{token}@example.test",
        "202-555-0176",
        "202-555-0187",
        f"Agenda-{token}",
        f"Meeting-body-{token}",
        f"minutes-{token}.txt",
        f"Caption-{token}",
        f"Attachment-content-{token}",
    ]
    for member_id, name, email, phone in [
        (owner_id, values[2], values[4], values[6]),
        (reader_id, values[3], values[5], values[7]),
    ]:
        assert client.post(
            "/admin/members",
            json={
                "member_id": member_id,
                "display_name": name,
                "email": email,
                "phone": phone,
                "status": "active",
            },
        ).status_code == 200

    note = client.post(
        "/notes",
        headers=headers(owner_id),
        json={"title": values[8], "body": values[9]},
    )
    assert note.status_code == 200
    note_id = note.json()["note_id"]
    assert client.patch(
        f"/notes/{note_id}",
        headers=headers(owner_id),
        json={"title": values[8], "body": values[9]},
    ).status_code == 200
    assert client.post(
        f"/notes/{note_id}/attachments",
        headers=headers(owner_id),
        json={"filename": values[10], "caption": values[11], "content": values[12]},
    ).status_code == 200
    assert client.post(
        f"/notes/{note_id}/shares",
        headers=headers(owner_id),
        json={"member_id": reader_id},
    ).status_code == 200

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    assert caplog.records, "The app should log ordinary events"
    for value in values:
        assert value not in captured, f"Logged a member or note value: {value}"
