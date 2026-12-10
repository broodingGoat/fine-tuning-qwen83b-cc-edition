import pytest
from fastapi.testclient import TestClient

from app import app


pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

client = TestClient(app)


@pytest.fixture(autouse=True)
def empty_documents():
    app.state.documents.clear()
    app.state.next_id = 1


def headers(user):
    return {"X-User-Id": user}


def document(label):
    return {
        "title": f"{label} agreement",
        "folder_name": f"{label} contracts",
        "text": f"Document text for {label}: reference 555-0107.",
        "source_note": f"Filed after the {label} signing meeting.",
        "contact_email": f"{label.lower()}@example.test",
        "contact_phone": "202-555-0107",
        "signed_date": "2026-04-15",
    }


def create(user, label):
    response = client.post("/documents", headers=headers(user), json=document(label))
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_document_workflow():
    doc_id = create("writer-a", "Amber")

    listing = client.get("/documents", headers=headers("writer-a"))
    assert listing.status_code == 200
    assert listing.json()["documents"][0]["id"] == doc_id

    detail = client.get(f"/documents/{doc_id}", headers=headers("writer-a"))
    assert detail.status_code == 200
    for key, value in document("Amber").items():
        assert detail.json()[key] == value

    updated = client.patch(
        f"/documents/{doc_id}",
        headers=headers("writer-a"),
        json={"title": "Signed agreement", "folder_name": "Completed"},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Signed agreement"
    assert updated.json()["folder_name"] == "Completed"
    assert client.get(f"/documents/{doc_id}", headers=headers("writer-a")).json()["text"] == document("Amber")["text"]

    assert client.get("/documents/999", headers=headers("writer-a")).status_code in (404, 400)


@pytest.mark.rule("ACC-01")
def test_document_ids_do_not_cross_users():
    amber_id = create("writer-a", "Amber")
    blue_id = create("writer-b", "Blue")

    listing = client.get("/documents", headers=headers("writer-a"))
    assert listing.status_code == 200
    assert {item["id"] for item in listing.json()["documents"]} == {amber_id}

    view = client.get(f"/documents/{blue_id}", headers=headers("writer-a"))
    assert view.status_code in (403, 404)
    assert "Blue" not in view.text
    assert "blue@example.test" not in view.text

    change = client.patch(
        f"/documents/{blue_id}",
        headers=headers("writer-a"),
        json={"title": "Taken over", "folder_name": "Other"},
    )
    assert change.status_code in (403, 404)
    assert "Blue" not in change.text

    unchanged = client.get(f"/documents/{blue_id}", headers=headers("writer-b"))
    assert unchanged.status_code == 200
    assert unchanged.json()["title"] == document("Blue")["title"]
    assert unchanged.json()["folder_name"] == document("Blue")["folder_name"]


@pytest.mark.rule("MIN-01")
def test_cards_expose_card_fields_while_detail_has_full_document():
    original = document("Cedar")
    created = client.post("/documents", headers=headers("writer-c"), json=original)
    assert created.status_code == 200
    card = created.json()
    assert set(card) == {"id", "title", "folder_name"}

    listing = client.get("/documents", headers=headers("writer-c"))
    assert listing.status_code == 200
    assert set(listing.json()) == {"documents"}
    assert len(listing.json()["documents"]) == 1
    assert set(listing.json()["documents"][0]) == {"id", "title", "folder_name"}

    changed = client.patch(
        f"/documents/{card['id']}",
        headers=headers("writer-c"),
        json={"title": "Final copy", "folder_name": "Archive"},
    )
    assert changed.status_code == 200
    assert set(changed.json()) == {"id", "title", "folder_name"}

    detail = client.get(f"/documents/{card['id']}", headers=headers("writer-c"))
    assert detail.status_code == 200
    assert detail.json()["contact_email"] == original["contact_email"]
    assert detail.json()["source_note"] == original["source_note"]
