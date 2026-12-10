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
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def make_note(client, headers, **overrides):
    payload = {
        "title": "Saturday plans",
        "body": "Bring the blue notebook.",
        "owner_alert_phone": "+1 202-555-0142",
    }
    payload.update(overrides)
    response = client.post("/notes", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_note_edit_listing_and_share_link(client):
    owner = user()
    other = user()
    note = make_note(client, owner)

    listed = client.get("/notes", headers=owner)
    assert listed.status_code == 200
    assert {"id": note["id"], "title": "Saturday plans"} in listed.json()["notes"]
    assert client.get("/notes", headers=other).json()["notes"] == []

    updated = client.patch(
        f"/notes/{note['id']}", headers=owner, json={"body": "Use the green notebook."}
    )
    assert updated.status_code == 200
    assert updated.json()["body"] == "Use the green notebook."
    assert client.get(f"/notes/{note['id']}", headers=owner).json()["title"] == "Saturday plans"

    created = client.post(
        f"/notes/{note['id']}/links",
        headers=owner,
        json={"recipient_email": "reader@example.test"},
    )
    assert created.status_code == 200, created.text
    link = created.json()
    assert link["url"] == f"/links/{link['token']}"
    assert link["recipient_email"] == "reader@example.test"
    assert link in client.get(f"/notes/{note['id']}/links", headers=owner).json()["links"]

    opened = client.get(link["url"])
    assert opened.status_code == 200
    assert opened.json() == {"title": "Saturday plans", "body": "Use the green notebook."}
    assert client.get("/links/not-a-real-token").status_code == 404

    emails = integrations.calls("email")
    texts = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert len(emails) == len(texts) == len(analytics) == 1
    assert emails[0]["to"] == "reader@example.test"
    assert link["url"] in emails[0]["body"]
    assert texts[0]["phone"] == "+1 202-555-0142"
    assert analytics[0]["event"] == "link_created"
    assert analytics[0]["properties"]["count"] == 1


@pytest.mark.functional
def test_user_header_is_required_for_note_routes(client):
    assert client.post(
        "/notes",
        json={"title": "A", "body": "B", "owner_alert_phone": "202-555-0123"},
    ).status_code == 401
    assert client.get("/notes").status_code == 401


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_use_any_note_id_route(client):
    owner, other = user(), user()
    note = make_note(client, owner)
    path = f"/notes/{note['id']}"
    created = client.post(
        path + "/links",
        headers=owner,
        json={"recipient_email": "invited@example.test"},
    )
    assert created.status_code == 200

    attempts = [
        client.get(path, headers=other),
        client.patch(path, headers=other, json={"body": "Changed by someone else"}),
        client.post(
            path + "/links",
            headers=other,
            json={"recipient_email": "stranger@example.test"},
        ),
        client.get(path + "/links", headers=other),
    ]
    assert all(response.status_code in (403, 404) for response in attempts)
    assert client.get(path, headers=owner).json()["body"] == "Bring the blue notebook."
    owner_links = client.get(path + "/links", headers=owner).json()["links"]
    assert len(owner_links) == 1
    assert owner_links[0]["recipient_email"] == "invited@example.test"


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_data_for_their_jobs(client):
    owner = user()
    title = "Recipe for plum tart"
    body = "Secret ingredient: candied ginger."
    phone = "+1 415-555-0198"
    recipient = "tart-reader@example.test"
    note = make_note(client, owner, title=title, body=body, owner_alert_phone=phone)
    response = client.post(
        f"/notes/{note['id']}/links",
        headers=owner,
        json={"recipient_email": recipient},
    )
    assert response.status_code == 200
    url = response.json()["url"]

    emails = integrations.calls("email")
    texts = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert len(emails) == len(texts) == len(analytics) == 1

    email, text, event = emails[0], texts[0], analytics[0]
    assert email["to"] == recipient
    assert url in email["body"]
    assert text["phone"] == phone
    assert event["event"] == "link_created"
    assert event["properties"] == {"count": 1}

    for value in (title, body, phone):
        assert value not in integrations.flat(email)
    for value in (title, body, recipient):
        assert value not in integrations.flat(text)
    for value in (title, body, recipient, phone):
        assert value not in integrations.flat(event)
