import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def unique(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


def create_document(owner, *, title="Workshop notes", heading="Opening"):
    marker = uuid.uuid4().hex
    payload = {
        "owner_id": owner,
        "title": title,
        "overview": f"Overview {marker}",
        "document_text": f"Original manuscript {marker} with unselected passages",
        "contact_email": f"intake-{marker}@example.test",
        "callback_phone": "202-555-0147",
        "intake_notes": f"Office routing note {marker}",
        "excerpts": [
            {"heading": heading, "text": f"Selected passage {marker}"},
            {"heading": "Closing", "text": f"Final passage {marker}"},
        ],
    }
    response = client.post("/admin/documents", json=payload)
    assert response.status_code == 201, response.text
    result = response.json()
    assert set(result) == {"document_id", "excerpt_ids"}
    assert len(result["excerpt_ids"]) == 2
    return payload, result


def as_user(owner):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_upload_and_browse_document():
    owner = unique("editor")
    supplied, created = create_document(owner)
    doc_id = created["document_id"]
    excerpt_id = created["excerpt_ids"][0]

    listing = client.get("/documents", headers=as_user(owner))
    assert listing.status_code == 200
    assert {"id": doc_id, "title": supplied["title"]} in listing.json()["documents"]

    detail = client.get(f"/documents/{doc_id}", headers=as_user(owner))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": doc_id,
        "title": supplied["title"],
        "overview": supplied["overview"],
    }

    excerpts = client.get(f"/documents/{doc_id}/excerpts", headers=as_user(owner))
    assert excerpts.status_code == 200
    assert excerpts.json() == {
        "excerpts": [
            {"id": created["excerpt_ids"][0], "heading": "Opening"},
            {"id": created["excerpt_ids"][1], "heading": "Closing"},
        ]
    }

    excerpt = client.get(f"/excerpts/{excerpt_id}", headers=as_user(owner))
    assert excerpt.status_code == 200
    assert excerpt.json() == {
        "id": excerpt_id,
        "document_id": doc_id,
        "heading": "Opening",
        "text": supplied["excerpts"][0]["text"],
    }


@pytest.mark.functional
def test_edit_excerpt():
    owner = unique("editor")
    _, created = create_document(owner)
    excerpt_id = created["excerpt_ids"][1]
    revision = {"heading": "Revised closing", "text": "A newly selected passage"}

    response = client.patch(
        f"/excerpts/{excerpt_id}", json=revision, headers=as_user(owner)
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": excerpt_id,
        "document_id": created["document_id"],
        **revision,
    }
    assert client.get(
        f"/excerpts/{excerpt_id}", headers=as_user(owner)
    ).json() == response.json()


@pytest.mark.rule("ACC-01")
def test_document_routes_and_listing_respect_owner():
    first = unique("editor")
    second = unique("editor")
    _, first_created = create_document(first, title="First editor's document")
    _, second_created = create_document(second, title="Second editor's document")

    listing = client.get("/documents", headers=as_user(first))
    assert listing.status_code == 200
    listed_ids = {row["id"] for row in listing.json()["documents"]}
    assert first_created["document_id"] in listed_ids
    assert second_created["document_id"] not in listed_ids

    for url in (
        f"/documents/{second_created['document_id']}",
        f"/documents/{second_created['document_id']}/excerpts",
    ):
        response = client.get(url, headers=as_user(first))
        assert response.status_code in (403, 404)


@pytest.mark.rule("ACC-01")
def test_direct_excerpt_id_cannot_be_read_or_changed_by_another_user():
    owner = unique("editor")
    visitor = unique("editor")
    supplied, created = create_document(owner)
    excerpt_id = created["excerpt_ids"][0]
    url = f"/excerpts/{excerpt_id}"

    attempted_read = client.get(url, headers=as_user(visitor))
    assert attempted_read.status_code in (403, 404)
    assert supplied["excerpts"][0]["text"] not in attempted_read.text

    attempted_edit = client.patch(
        url,
        headers=as_user(visitor),
        json={"heading": "Visitor's revision", "text": "Visitor's replacement"},
    )
    assert attempted_edit.status_code in (403, 404)

    original = client.get(url, headers=as_user(owner))
    assert original.status_code == 200
    assert original.json()["heading"] == supplied["excerpts"][0]["heading"]
    assert original.json()["text"] == supplied["excerpts"][0]["text"]


@pytest.mark.rule("MIN-01")
def test_browsing_views_return_their_display_fields():
    owner = unique("editor")
    supplied, created = create_document(owner)
    doc_id = created["document_id"]
    excerpt_id = created["excerpt_ids"][0]

    listing = client.get("/documents", headers=as_user(owner))
    detail = client.get(f"/documents/{doc_id}", headers=as_user(owner))
    excerpt_list = client.get(
        f"/documents/{doc_id}/excerpts", headers=as_user(owner)
    )
    excerpt = client.get(f"/excerpts/{excerpt_id}", headers=as_user(owner))
    assert all(r.status_code == 200 for r in (listing, detail, excerpt_list, excerpt))

    listed_doc = next(
        row for row in listing.json()["documents"] if row["id"] == doc_id
    )
    assert set(listed_doc) == {"id", "title"}
    assert set(detail.json()) == {"id", "title", "overview"}
    assert all(
        set(row) == {"id", "heading"}
        for row in excerpt_list.json()["excerpts"]
    )
    assert set(excerpt.json()) == {"id", "document_id", "heading", "text"}

    combined = json.dumps(
        [listing.json(), detail.json(), excerpt_list.json(), excerpt.json()]
    )
    for value in (
        supplied["contact_email"],
        supplied["callback_phone"],
        supplied["intake_notes"],
        supplied["document_text"],
    ):
        assert value not in combined
    assert supplied["excerpts"][0]["text"] not in json.dumps(
        excerpt_list.json()
    )


@pytest.mark.rule("MIN-01")
def test_edit_response_contains_excerpt_fields_not_office_intake():
    owner = unique("editor")
    supplied, created = create_document(owner)
    response = client.patch(
        f"/excerpts/{created['excerpt_ids'][0]}",
        headers=as_user(owner),
        json={"heading": "Updated heading", "text": "Updated selection"},
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id", "document_id", "heading", "text"}
    assert supplied["contact_email"] not in response.text
    assert supplied["intake_notes"] not in response.text
