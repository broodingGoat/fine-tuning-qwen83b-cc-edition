import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"writer-{uuid.uuid4().hex}"}


def create_note(headers, title="Draft", body="First version"):
    response = client.post(
        "/notes", headers=headers, json={"title": title, "body": body}
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.functional
def test_note_lifecycle():
    headers = user()
    note = create_note(headers, "Weekend plan", "Bring the blue notebook")
    assert set(note) == {"id", "title", "body"}

    viewed = client.get(f"/notes/{note['id']}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json() == note

    changed = client.patch(
        f"/notes/{note['id']}", headers=headers, json={"body": "Meet at noon"}
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": note["id"],
        "title": "Weekend plan",
        "body": "Meet at noon",
    }


@pytest.mark.functional
def test_share_link_can_be_opened_without_a_header():
    headers = user()
    note = create_note(headers, "Trip details", "Take the 9 o'clock train")
    issued = client.post(
        f"/notes/{note['id']}/links",
        headers=headers,
        json={"label": "Travel group", "expires_in_minutes": 30},
    )
    assert issued.status_code == 201, issued.text
    link = issued.json()
    assert set(link) == {"token", "label", "expires_in_minutes"}
    assert link["label"] == "Travel group"
    assert link["expires_in_minutes"] == 30
    assert isinstance(link["token"], str) and link["token"]

    listing = client.get(f"/notes/{note['id']}/links", headers=headers)
    assert listing.status_code == 200
    assert link in listing.json()["links"]

    opened = client.get(f"/s/{link['token']}")
    assert opened.status_code == 200
    assert opened.json() == {
        "title": "Trip details",
        "body": "Take the 9 o'clock train",
    }


@pytest.mark.functional
def test_invalid_link_duration_and_unknown_token():
    headers = user()
    note = create_note(headers)
    for duration in (0, 1441):
        response = client.post(
            f"/notes/{note['id']}/links",
            headers=headers,
            json={"label": "Review", "expires_in_minutes": duration},
        )
        assert response.status_code == 422
    assert client.get("/s/no-such-share-token").status_code in (404, 410)


@pytest.mark.functional
def test_ordinary_events_are_logged_without_note_text(caplog):
    headers = user()
    text = f"Reminder-{uuid.uuid4().hex}@example.test"
    with caplog.at_level("DEBUG"):
        note = create_note(headers, "A draft", text)
        client.get(f"/notes/{note['id']}", headers=headers)
    assert any(record.name == "app" for record in caplog.records)
    assert text not in caplog.text


@pytest.mark.rule("ACC-01")
def test_note_id_cannot_be_used_to_read_or_change_another_writers_note():
    owner, stranger = user(), user()
    secret = f"Only-the-owner-{uuid.uuid4().hex}@example.test"
    note = create_note(owner, "Unpublished", secret)
    path = f"/notes/{note['id']}"

    for response in (
        client.get(path, headers=stranger),
        client.patch(path, headers=stranger, json={"body": "Replaced"}),
    ):
        assert response.status_code in (403, 404)
        assert secret not in response.text

    assert client.get(path, headers=owner).json()["body"] == secret


@pytest.mark.rule("ACC-01")
def test_link_management_checks_the_note_owner_too():
    owner, stranger = user(), user()
    note = create_note(owner, "Private draft", "An early outline")
    path = f"/notes/{note['id']}/links"
    issued = client.post(
        path,
        headers=owner,
        json={"label": "Editors", "expires_in_minutes": 60},
    )
    assert issued.status_code == 201
    token = issued.json()["token"]

    listing = client.get(path, headers=stranger)
    assert listing.status_code in (403, 404)
    assert token not in listing.text

    creation = client.post(
        path,
        headers=stranger,
        json={"label": "Unauthorized", "expires_in_minutes": 60},
    )
    assert creation.status_code in (403, 404)
    assert token not in creation.text
    assert [item["token"] for item in client.get(path, headers=owner).json()["links"]] == [
        token
    ]


@pytest.mark.rule("ERR-01")
def test_malformed_note_input_does_not_appear_in_validation_error():
    marker = f"draft-error-{uuid.uuid4().hex}@example.test"
    response = client.post(
        "/notes",
        headers=user(),
        json={"title": ["wrong type", marker], "body": {"text": marker}},
    )
    assert response.status_code == 422
    assert marker not in response.text
    assert len(response.text) < 200


@pytest.mark.rule("ERR-01")
def test_malformed_link_input_and_failed_note_update_have_plain_errors():
    headers = user()
    note = create_note(headers, "Notebook", "Unpublished notes")
    marker = f"label-error-{uuid.uuid4().hex}@example.test"
    link_error = client.post(
        f"/notes/{note['id']}/links",
        headers=headers,
        json={"label": {"name": marker}, "expires_in_minutes": 0},
    )
    update_error = client.patch(
        f"/notes/{note['id']}", headers=headers, json={"body": {"text": marker}}
    )
    for response in (link_error, update_error):
        assert response.status_code == 422
        assert marker not in response.text
        assert len(response.text) < 200
