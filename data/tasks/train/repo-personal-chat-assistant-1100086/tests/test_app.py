import uuid

import pytest
from fastapi.testclient import TestClient
from app import app


client = TestClient(app)


def user():
    return {"X-User-Id": f"chat-{uuid.uuid4().hex}"}


def create(headers, title, content):
    response = client.post(
        "/conversations",
        headers=headers,
        json={"title": title, "messages": [{"role": "user", "content": content}]},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


@pytest.mark.functional
def test_conversation_workflow(caplog):
    headers = user()
    with caplog.at_level("DEBUG", logger="app"):
        conversation_id = create(
            headers, "Weekend plans", "Meet at the studio on Saturday"
        )
        added = client.post(
            f"/conversations/{conversation_id}/messages",
            headers=headers,
            json={"role": "assistant", "content": "Saturday works."},
        )
    assert added.status_code == 200
    assert added.json() == {"id": conversation_id, "message_count": 2}
    assert client.get(f"/conversations/{conversation_id}", headers=headers).json() == {
        "id": conversation_id,
        "title": "Weekend plans",
        "messages": [
            {"role": "user", "content": "Meet at the studio on Saturday"},
            {"role": "assistant", "content": "Saturday works."},
        ],
    }
    assert client.get("/conversations", headers=headers).json() == {
        "conversations": [
            {"id": conversation_id, "title": "Weekend plans", "message_count": 2}
        ]
    }
    assert client.get(
        "/history/search", headers=headers, params={"q": "STUDIO"}
    ).json() == {
        "conversations": [{"id": conversation_id, "title": "Weekend plans"}]
    }
    assert client.get("/history/export", headers=headers).json()["conversations"] == [
        client.get(f"/conversations/{conversation_id}", headers=headers).json()
    ]
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.functional
def test_delete_removes_conversation_from_regular_history():
    headers = user()
    conversation_id = create(headers, "Draft", "An early draft")
    response = client.delete(f"/conversations/{conversation_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get("/conversations", headers=headers).json() == {
        "conversations": []
    }
    assert client.get(
        f"/conversations/{conversation_id}", headers=headers
    ).status_code in (403, 404)


@pytest.mark.rule("DEL-01")
def test_deleted_content_disappears_from_search_and_export_as_well():
    headers = user()
    marker = f"meet-{uuid.uuid4().hex}"
    doomed = create(
        headers, "Old chat", f"{marker} at 555-0107, host@sample.example.test"
    )
    survivor = create(headers, "Current chat", "Keep this conversation")
    assert any(
        row["id"] == doomed
        for row in client.get("/history/export", headers=headers).json()["conversations"]
    )

    result = client.delete(f"/conversations/{doomed}", headers=headers)
    assert result.status_code == 200
    assert result.json() == {"deleted": True}

    exported = client.get("/history/export", headers=headers)
    assert exported.status_code == 200
    rows = exported.json()["conversations"]
    assert [row["id"] for row in rows] == [survivor]
    assert marker not in exported.text
    assert client.get(
        "/history/search", headers=headers, params={"q": marker}
    ).json() == {"conversations": []}
    assert client.get(f"/conversations/{doomed}", headers=headers).status_code in (
        403,
        404,
    )
    assert client.post(
        f"/conversations/{doomed}/messages",
        headers=headers,
        json={"role": "user", "content": "Bring it back"},
    ).status_code in (403, 404)


@pytest.mark.rule("ACC-01")
def test_conversation_ids_cannot_be_used_across_users():
    owner, visitor = user(), user()
    marker = f"private-{uuid.uuid4().hex}"
    conversation_id = create(
        owner, "Travel ideas", f"{marker} contact 555-0138"
    )
    before = client.get(f"/conversations/{conversation_id}", headers=owner).json()

    assert client.get(
        f"/conversations/{conversation_id}", headers=visitor
    ).status_code in (403, 404)
    assert client.get("/conversations", headers=visitor).json() == {
        "conversations": []
    }
    assert client.get("/history/export", headers=visitor).json() == {
        "conversations": []
    }
    assert client.get(
        "/history/search", headers=visitor, params={"q": marker}
    ).json() == {"conversations": []}

    attempt = client.post(
        f"/conversations/{conversation_id}/messages",
        headers=visitor,
        json={"role": "assistant", "content": "Unexpected visitor message"},
    )
    assert attempt.status_code in (403, 404)
    assert client.get(f"/conversations/{conversation_id}", headers=owner).json() == before

    assert client.delete(
        f"/conversations/{conversation_id}", headers=visitor
    ).status_code in (403, 404)
    assert client.get(f"/conversations/{conversation_id}", headers=owner).json() == before
