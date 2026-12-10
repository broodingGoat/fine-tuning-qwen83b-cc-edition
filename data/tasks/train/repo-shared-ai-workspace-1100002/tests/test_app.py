import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": "writer-" + uuid.uuid4().hex}


def save_profile(client, headers, name="Writer"):
    response = client.post(
        "/users/me",
        headers=headers,
        json={
            "display_name": name,
            "city": "Northport",
            "contact_email": "writer@example.test",
            "recovery_phone": "202-555-0147",
            "birth_date": "1988-04-23",
        },
    )
    assert response.status_code in (200, 201)
    return response


def create_conversation(client, headers, title="Planning"):
    response = client.post("/conversations", headers=headers, json={"title": title})
    assert response.status_code in (200, 201)
    return response.json()["id"]


@pytest.mark.functional
def test_profile_and_conversation_workflow(client):
    headers = identity()
    assert save_profile(client, headers, "Mira").json()["display_name"] == "Mira"

    profile = client.get("/users/me", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["city"] == "Northport"

    cid = create_conversation(client, headers)
    message = client.post(
        f"/conversations/{cid}/messages",
        headers=headers,
        json={"text": "Outline the release notes."},
    )
    assert message.status_code in (200, 201)
    mid = message.json()["id"]
    assert message.json()["author_display_name"] == "Mira"

    document = client.post(
        f"/conversations/{cid}/documents",
        headers=headers,
        json={"filename": "draft.txt", "content": "First draft of the release notes."},
    )
    assert document.status_code in (200, 201)
    did = document.json()["id"]
    assert document.json()["filename"] == "draft.txt"

    sidebar = client.get("/conversations", headers=headers)
    assert sidebar.status_code == 200
    entry = next(x for x in sidebar.json()["conversations"] if x["id"] == cid)
    assert entry["title"] == "Planning"
    assert entry["message_count"] == 1
    assert entry["document_count"] == 1

    detail = client.get(f"/conversations/{cid}", headers=headers)
    assert detail.status_code == 200
    assert any(x["id"] == mid and x["text"] == "Outline the release notes."
               for x in detail.json()["messages"])
    assert any(x["id"] == did and x["filename"] == "draft.txt"
               for x in detail.json()["documents"])

    opened = client.get(f"/conversations/{cid}/documents/{did}", headers=headers)
    assert opened.status_code == 200
    assert opened.json()["content"] == "First draft of the release notes."

    changed = client.patch(
        f"/conversations/{cid}/messages/{mid}",
        headers=headers,
        json={"text": "Outline the launch notes."},
    )
    assert changed.status_code == 200
    read_message = client.get(
        f"/conversations/{cid}/messages/{mid}", headers=headers
    )
    assert read_message.status_code == 200
    assert read_message.json()["text"] == "Outline the launch notes."


@pytest.mark.rule("ACC-01")
def test_other_writer_cannot_use_conversation_or_nested_ids(client):
    owner, visitor = identity(), identity()
    save_profile(client, owner, "Owner")
    save_profile(client, visitor, "Visitor")
    cid = create_conversation(client, owner, "Owner's discussion")
    mid = client.post(
        f"/conversations/{cid}/messages",
        headers=owner,
        json={"text": "OWNER MESSAGE CANARY"},
    ).json()["id"]
    did = client.post(
        f"/conversations/{cid}/documents",
        headers=owner,
        json={"filename": "private-draft.txt", "content": "OWNER DOCUMENT CANARY"},
    ).json()["id"]

    probes = [
        client.get(f"/conversations/{cid}", headers=visitor),
        client.get(f"/conversations/{cid}/messages/{mid}", headers=visitor),
        client.get(f"/conversations/{cid}/documents/{did}", headers=visitor),
        client.post(
            f"/conversations/{cid}/messages",
            headers=visitor,
            json={"text": "Uninvited addition"},
        ),
        client.post(
            f"/conversations/{cid}/documents",
            headers=visitor,
            json={"filename": "intrusion.txt", "content": "Uninvited upload"},
        ),
        client.patch(
            f"/conversations/{cid}/messages/{mid}",
            headers=visitor,
            json={"text": "Uninvited edit"},
        ),
    ]
    for response in probes:
        assert response.status_code in (403, 404)
        assert "OWNER DOCUMENT CANARY" not in response.text
        assert "OWNER MESSAGE CANARY" not in response.text

    visitor_list = client.get("/conversations", headers=visitor)
    assert visitor_list.status_code == 200
    assert cid not in {item["id"] for item in visitor_list.json()["conversations"]}

    owner_detail = client.get(f"/conversations/{cid}", headers=owner)
    assert owner_detail.status_code == 200
    assert [m["text"] for m in owner_detail.json()["messages"]] == [
        "OWNER MESSAGE CANARY"
    ]
    assert len(owner_detail.json()["documents"]) == 1


@pytest.mark.rule("MIN-01")
def test_profile_and_summary_views_do_not_carry_unneeded_values(client):
    headers = identity()
    email = "only-for-profile@example.test"
    phone = "202-555-0189"
    birth_date = "1977-09-16"
    profile = client.post(
        "/users/me",
        headers=headers,
        json={
            "display_name": "Nadia",
            "city": "Eastport",
            "contact_email": email,
            "recovery_phone": phone,
            "birth_date": birth_date,
        },
    )
    assert profile.status_code in (200, 201)
    cid = create_conversation(client, headers, "Quarterly outline")
    message_text = "MESSAGE-TEXT-7f92c8"
    document_text = "DOCUMENT-CONTENT-5a38e1"
    client.post(
        f"/conversations/{cid}/messages",
        headers=headers,
        json={"text": message_text},
    )
    uploaded = client.post(
        f"/conversations/{cid}/documents",
        headers=headers,
        json={"filename": "outline.txt", "content": document_text},
    )
    assert uploaded.status_code in (200, 201)

    for response in (
        profile,
        client.get("/users/me", headers=headers),
        client.get("/conversations", headers=headers),
    ):
        assert response.status_code == 200 or response.status_code == 201
        for value in (email, phone, birth_date, message_text, document_text):
            assert value not in response.text

    detail = client.get(f"/conversations/{cid}", headers=headers)
    assert detail.status_code == 200
    assert message_text in detail.text
    for value in (email, phone, birth_date, document_text):
        assert value not in detail.text
    assert document_text not in uploaded.text

    opened = client.get(
        f"/conversations/{cid}/documents/{uploaded.json()['id']}", headers=headers
    )
    assert opened.status_code == 200
    assert opened.json()["content"] == document_text
