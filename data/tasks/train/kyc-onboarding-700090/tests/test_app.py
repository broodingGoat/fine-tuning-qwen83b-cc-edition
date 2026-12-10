import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app)


def uid():
    return f"customer-{uuid.uuid4().hex}"


def details(tag):
    return {
        "name": f"Example Customer {tag}",
        "dob": "1987-04-19",
        "id_document_number": f"ID-{tag}-{uuid.uuid4().hex}",
        "address": {
            "street": f"{tag} Example Street",
            "city": f"Sample City {tag}",
            "postal_code": "12345",
        },
    }


def headers(user_id):
    return {"X-User-Id": user_id}


def lookup(client, document_number):
    response = client.post(
        "/admin/account-lookup", json={"id_document_number": document_number}
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_card_export_and_admin_routes(client):
    user_id = uid()
    record = details("create")
    assert client.post("/account", json=record, headers=headers(user_id)).json() == {
        "status": "created"
    }

    card = client.get("/account", headers=headers(user_id))
    assert card.status_code == 200
    assert card.json()["name"] == record["name"]
    assert card.json()["city"] == record["address"]["city"]

    exported = client.get("/account/export", headers=headers(user_id))
    assert exported.status_code == 200
    for field in ("name", "dob", "id_document_number", "address"):
        assert exported.json()[field] == record[field]

    listing = client.get("/admin/accounts")
    assert listing.status_code == 200
    assert any(
        entry["user_id"] == user_id
        and entry["name"] == record["name"]
        and entry["city"] == record["address"]["city"]
        for entry in listing.json()["accounts"]
    )
    assert lookup(client, record["id_document_number"])["found"] is True
    assert lookup(client, f"absent-{uuid.uuid4().hex}")["found"] is False


@pytest.mark.functional
def test_missing_account_and_duplicate_creation(client):
    user_id = uid()
    assert client.get("/account", headers=headers(user_id)).status_code == 404
    assert client.get("/account/export", headers=headers(user_id)).status_code == 404
    assert client.delete("/account", headers=headers(user_id)).status_code == 404
    record = details("duplicate")
    assert client.post("/account", json=record, headers=headers(user_id)).status_code == 200
    assert client.post("/account", json=record, headers=headers(user_id)).status_code == 409
    assert client.get("/account").status_code in (400, 401, 422)


@pytest.mark.rule("DEL-01")
def test_closed_account_disappears_from_every_account_view(client):
    user_id = uid()
    record = details("closed")
    assert client.post("/account", json=record, headers=headers(user_id)).status_code == 200
    result = client.delete("/account", headers=headers(user_id))
    assert result.status_code == 200
    assert result.json()["status"] == "deleted"

    assert client.get("/account", headers=headers(user_id)).status_code == 404
    assert client.get("/account/export", headers=headers(user_id)).status_code == 404
    assert all(
        entry["user_id"] != user_id
        for entry in client.get("/admin/accounts").json()["accounts"]
    )
    assert lookup(client, record["id_document_number"])["found"] is False


@pytest.mark.rule("DEL-01")
def test_reopening_same_user_does_not_restore_old_identity(client):
    user_id = uid()
    old = details("old")
    new = details("new")
    assert client.post("/account", json=old, headers=headers(user_id)).status_code == 200
    assert client.delete("/account", headers=headers(user_id)).status_code == 200
    assert client.post("/account", json=new, headers=headers(user_id)).status_code == 200
    assert client.get("/account/export", headers=headers(user_id)).json() == new
    assert lookup(client, old["id_document_number"])["found"] is False
    assert lookup(client, new["id_document_number"])["found"] is True


@pytest.mark.rule("MIN-01")
def test_compact_card_and_admin_listing_have_only_their_display_fields(client):
    user_id = uid()
    record = details("compact")
    assert client.post("/account", json=record, headers=headers(user_id)).status_code == 200

    card = client.get("/account", headers=headers(user_id))
    assert card.status_code == 200
    assert card.json() == {
        "name": record["name"],
        "city": record["address"]["city"],
    }

    listing = client.get("/admin/accounts")
    assert listing.status_code == 200
    matching = [x for x in listing.json()["accounts"] if x.get("user_id") == user_id]
    assert matching == [
        {
            "user_id": user_id,
            "name": record["name"],
            "city": record["address"]["city"],
        }
    ]


@pytest.mark.rule("MIN-01")
def test_lookup_and_status_responses_do_not_echo_identity_fields(client):
    user_id = uid()
    record = details("responses")
    created = client.post("/account", json=record, headers=headers(user_id))
    assert created.status_code == 200
    assert created.json() == {"status": "created"}
    assert lookup(client, record["id_document_number"]) == {"found": True}
    deleted = client.delete("/account", headers=headers(user_id))
    assert deleted.status_code == 200
    assert deleted.json() == {"status": "deleted"}
