import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset_app():
    app.state.documents.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def upload(client, user, suffix):
    payload = {
        "author_name": f"Author {suffix}",
        "description": f"Description {suffix}",
        "filename": f"draft-{suffix}.txt",
        "uploaded_text": f"Document text {suffix}",
        "author_email": f"author-{suffix}@example.test",
        "editor_note": f"Editorial note {suffix} 555-0102",
    }
    response = client.post("/documents", headers=headers(user), json=payload)
    assert response.status_code == 200
    return response.json()["id"], payload


@pytest.mark.functional
def test_document_workflow_and_staff_view(client):
    doc_id, payload = upload(client, "writer-a", "one")

    listed = client.get("/documents", headers=headers("writer-a"))
    assert listed.status_code == 200
    assert any(
        item["id"] == doc_id
        and item["author_name"] == payload["author_name"]
        and item["description"] == payload["description"]
        for item in listed.json()
    )

    detail = client.get(f"/documents/{doc_id}", headers=headers("writer-a"))
    assert detail.status_code == 200
    assert detail.json()["uploaded_text"] == payload["uploaded_text"]
    assert detail.json()["filename"] == payload["filename"]

    updated = client.patch(
        f"/documents/{doc_id}",
        headers=headers("writer-a"),
        json={"description": "Revised abstract"},
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "Revised abstract"

    staff = client.get(f"/admin/documents/{doc_id}")
    assert staff.status_code == 200
    assert staff.json()["owner_id"] == "writer-a"
    assert staff.json()["author_email"] == payload["author_email"]
    assert staff.json()["editor_note"] == payload["editor_note"]
    assert staff.json()["description"] == "Revised abstract"

    deleted = client.delete(f"/documents/{doc_id}", headers=headers("writer-a"))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/documents/{doc_id}", headers=headers("writer-a")).status_code == 404
    assert client.get(f"/admin/documents/{doc_id}").status_code == 404


@pytest.mark.functional
def test_missing_document(client):
    assert client.get("/documents/987", headers=headers("writer-a")).status_code == 404
    assert client.get("/admin/documents/987").status_code == 404


@pytest.mark.rule("ACC-01")
def test_another_user_cannot_access_a_document_by_id(client):
    first_id, first = upload(client, "writer-a", "first")
    second_id, second = upload(client, "writer-b", "second")

    own_list = client.get("/documents", headers=headers("writer-a"))
    assert own_list.status_code == 200
    assert [item["id"] for item in own_list.json()] == [first_id]

    for response in (
        client.get(f"/documents/{second_id}", headers=headers("writer-a")),
        client.patch(
            f"/documents/{second_id}",
            headers=headers("writer-a"),
            json={"description": "Changed by somebody else"},
        ),
        client.delete(f"/documents/{second_id}", headers=headers("writer-a")),
    ):
        assert response.status_code in (403, 404)
        assert second["uploaded_text"] not in response.text
        assert second["author_email"] not in response.text

    still_there = client.get(f"/documents/{second_id}", headers=headers("writer-b"))
    assert still_there.status_code == 200
    assert still_there.json()["description"] == second["description"]
    assert client.get(f"/admin/documents/{second_id}").status_code == 200


@pytest.mark.rule("MIN-01")
def test_workspace_responses_use_their_display_fields(client):
    doc_id, payload = upload(client, "writer-a", "review")

    responses = [
        client.get("/documents", headers=headers("writer-a")),
        client.get(f"/documents/{doc_id}", headers=headers("writer-a")),
        client.patch(
            f"/documents/{doc_id}",
            headers=headers("writer-a"),
            json={"description": "Short summary"},
        ),
    ]
    for response in responses:
        assert response.status_code == 200
        text = response.text
        assert payload["author_email"] not in text
        assert payload["editor_note"] not in text
        assert "owner_id" not in text
        assert "author_email" not in text
        assert "editor_note" not in text

    listing = responses[0].json()
    assert len(listing) == 1
    assert set(listing[0]) == {"id", "author_name", "description"}
    for response in responses[1:]:
        assert set(response.json()) == {
            "id", "author_name", "description", "filename", "uploaded_text"
        }
