import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def payload(tag):
    return {
        "document_type": "passport",
        "issuing_country": "GB",
        "document_number": f"FAKE-{tag}-7391",
        "holder_name": f"Example {tag}",
        "date_of_birth": "1991-04-12",
        "expiry_date": "2031-08-15",
        "review_note": f"Check the {tag} scan",
    }


def create(user, tag):
    response = client.post(
        "/identity/documents", headers=headers(user), json=payload(tag)
    )
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"id", "status"}
    assert isinstance(data["id"], int)
    assert data["status"] == "pending"
    return data["id"]


@pytest.mark.functional
def test_document_workflow():
    user = "workflow-customer"
    doc_id = create(user, "workflow")

    detail = client.get(f"/identity/documents/{doc_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": doc_id,
        "status": "pending",
        **payload("workflow"),
    }

    listing = client.get("/identity/documents", headers=headers(user))
    assert listing.status_code == 200
    assert {
        "id": doc_id,
        "document_type": "passport",
        "issuing_country": "GB",
        "expiry_date": "2031-08-15",
        "status": "pending",
    } in listing.json()

    changed = client.patch(
        f"/identity/documents/{doc_id}",
        headers=headers(user),
        json={"review_note": "New scan uploaded", "expiry_date": "2032-08-15"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": doc_id,
        "review_note": "New scan uploaded",
        "expiry_date": "2032-08-15",
        "status": "pending",
    }
    assert client.get(
        f"/identity/documents/{doc_id}", headers=headers(user)
    ).json()["review_note"] == "New scan uploaded"

    queue = client.get("/admin/identity/documents")
    assert queue.status_code == 200
    assert {
        "id": doc_id,
        "owner_user_id": user,
        "status": "pending",
        **{
            **payload("workflow"),
            "review_note": "New scan uploaded",
            "expiry_date": "2032-08-15",
        },
    } in queue.json()

    removed = client.delete(f"/identity/documents/{doc_id}", headers=headers(user))
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}
    assert client.get(
        f"/identity/documents/{doc_id}", headers=headers(user)
    ).status_code == 404
    assert all(
        item["id"] != doc_id
        for item in client.get("/identity/documents", headers=headers(user)).json()
    )


@pytest.mark.rule("ACC-01")
def test_changing_document_id_cannot_access_another_customers_document():
    owner = "access-owner"
    visitor = "access-visitor"
    doc_id = create(owner, "access-owner")
    visitor_id = create(visitor, "access-visitor")

    listing = client.get("/identity/documents", headers=headers(visitor))
    assert listing.status_code == 200
    assert visitor_id in {item["id"] for item in listing.json()}
    assert doc_id not in {item["id"] for item in listing.json()}

    assert client.get(
        f"/identity/documents/{doc_id}", headers=headers(visitor)
    ).status_code in (403, 404)
    assert client.patch(
        f"/identity/documents/{doc_id}",
        headers=headers(visitor),
        json={"review_note": "Changed by visitor", "expiry_date": "2040-01-01"},
    ).status_code in (403, 404)
    assert client.delete(
        f"/identity/documents/{doc_id}", headers=headers(visitor)
    ).status_code in (403, 404)

    original = client.get(f"/identity/documents/{doc_id}", headers=headers(owner))
    assert original.status_code == 200
    assert original.json()["review_note"] == payload("access-owner")["review_note"]
    assert original.json()["expiry_date"] == payload("access-owner")["expiry_date"]


@pytest.mark.rule("DEL-01")
def test_deleted_document_disappears_from_staff_queue_as_well_as_customer_routes():
    user = "deletion-customer"
    removed_id = create(user, "to-remove")
    retained_id = create(user, "to-keep")

    response = client.delete(
        f"/identity/documents/{removed_id}", headers=headers(user)
    )
    assert response.status_code == 200

    customer_docs = client.get("/identity/documents", headers=headers(user))
    assert customer_docs.status_code == 200
    assert removed_id not in {item["id"] for item in customer_docs.json()}
    assert retained_id in {item["id"] for item in customer_docs.json()}
    assert client.get(
        f"/identity/documents/{removed_id}", headers=headers(user)
    ).status_code == 404

    queue = client.get("/admin/identity/documents")
    assert queue.status_code == 200
    assert removed_id not in {item["id"] for item in queue.json()}
    assert retained_id in {item["id"] for item in queue.json()}
    assert "FAKE-to-remove-7391" not in queue.text
    assert "Check the to-remove scan" not in queue.text
