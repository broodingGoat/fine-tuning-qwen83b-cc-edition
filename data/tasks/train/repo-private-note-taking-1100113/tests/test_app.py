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


def person():
    uid = str(uuid.uuid4())
    headers = {"X-User-Id": uid}
    email = f"{uid}@example.test"
    response = client.post(
        "/me",
        headers=headers,
        json={"email": email, "display_name": "Example Writer"},
    )
    assert response.status_code == 200
    return headers, email


def note(headers, title="Shopping ideas", text="Try the new recipe"):
    response = client.post(
        "/notes", headers=headers, json={"title": title, "text": text}
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_profile_and_note_workflow(caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    headers, email = person()
    assert client.get("/me", headers=headers).json() == {
        "email": email,
        "display_name": "Example Writer",
    }

    created = note(headers)
    note_id = created["id"]
    assert isinstance(note_id, int)
    assert created == {
        "id": note_id,
        "title": "Shopping ideas",
        "text": "Try the new recipe",
        "starred": False,
    }
    assert client.get("/notes", headers=headers).json() == {
        "notes": [{"id": note_id, "title": "Shopping ideas", "starred": False}]
    }
    assert client.get(f"/notes/{note_id}", headers=headers).json() == created

    updated = client.patch(
        f"/notes/{note_id}",
        headers=headers,
        json={"title": "Weekend ideas", "text": "Make bread"},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "id": note_id,
        "title": "Weekend ideas",
        "text": "Make bread",
        "starred": False,
    }

    starred = client.post(
        f"/notes/{note_id}/star", headers=headers, json={"starred": True}
    )
    assert starred.status_code == 200
    assert starred.json() == {
        "id": note_id,
        "title": "Weekend ideas",
        "starred": True,
    }
    assert client.get(f"/notes/{note_id}", headers=headers).json()["starred"] is True
    assert client.delete(f"/notes/{note_id}", headers=headers).json() == {
        "deleted": True
    }
    assert client.get("/notes", headers=headers).json() == {"notes": []}
    assert client.get(f"/notes/{note_id}", headers=headers).status_code in (403, 404)
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.functional
def test_blank_titles_are_rejected():
    headers, _ = person()
    assert client.post(
        "/notes", headers=headers, json={"title": "  ", "text": "Draft"}
    ).status_code == 400
    created = note(headers)
    assert client.patch(
        f"/notes/{created['id']}",
        headers=headers,
        json={"title": "", "text": "Replacement"},
    ).status_code == 400
    assert client.get(f"/notes/{created['id']}", headers=headers).json() == created


@pytest.mark.rule("ACC-01")
def test_all_note_id_routes_respect_the_caller():
    owner, _ = person()
    other, _ = person()
    private_text = "The blue notebook is on the upper shelf"
    created = note(owner, text=private_text)
    note_id = created["id"]

    assert client.get("/notes", headers=other).json() == {"notes": []}
    attempts = [
        client.get(f"/notes/{note_id}", headers=other),
        client.patch(
            f"/notes/{note_id}",
            headers=other,
            json={"title": "Changed", "text": "Changed"},
        ),
        client.post(
            f"/notes/{note_id}/star", headers=other, json={"starred": True}
        ),
        client.delete(f"/notes/{note_id}", headers=other),
    ]
    for response in attempts:
        assert response.status_code in (403, 404)
        assert private_text not in response.text
    assert client.get(f"/notes/{note_id}", headers=owner).json() == created


@pytest.mark.rule("ERR-01")
def test_rejected_note_does_not_echo_its_contents():
    headers, _ = person()
    draft = f"Unsubmitted draft {uuid.uuid4()} for the example.test account"
    response = client.post(
        "/notes", headers=headers, json={"title": " ", "text": draft}
    )
    assert response.status_code == 400
    assert draft not in response.text
    assert len(response.text) < 200


@pytest.mark.rule("ERR-01")
def test_missing_note_error_has_no_traceback_or_internal_details():
    headers, _ = person()
    response = client.get("/notes/987654321", headers=headers)
    assert response.status_code in (403, 404)
    body = response.text.lower()
    assert "traceback" not in body
    assert "keyerror" not in body
    assert "987654321" not in body
