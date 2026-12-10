import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture
def identity():
    return {"X-User-Id": f"sales-{uuid.uuid4().hex}"}


def make_contact(identity, label):
    suffix = uuid.uuid4().hex[:10]
    payload = {
        "name": f"{label} Example",
        "email": f"{label.lower()}-{suffix}@example.test",
        "phone": "202-555-0148",
        "company": f"{label} Works",
    }
    response = client.post("/contacts", headers=identity, json=payload)
    assert response.status_code == 200
    contact = response.json()
    assert contact.keys() == {"id", "name", "email", "phone", "company"}
    assert {key: contact[key] for key in payload} == payload
    return contact


@pytest.mark.functional
def test_bulk_export_follows_requested_order(identity):
    first = make_contact(identity, "Avery")
    second = make_contact(identity, "Blair")

    response = client.post(
        "/exports",
        headers=identity,
        json={"contact_ids": [second["id"], first["id"]]},
    )
    assert response.status_code == 200
    assert response.json() == {"contacts": [second, first], "count": 2}

    listing = client.get("/contacts", headers=identity)
    assert listing.status_code == 200
    assert {item["id"] for item in listing.json()["contacts"]} == {
        first["id"],
        second["id"],
    }
    assert client.get(
        f"/contacts/{first['id']}", headers=identity
    ).json() == first


@pytest.mark.functional
def test_staff_export_has_current_contacts(identity):
    contact = make_contact(identity, "Casey")
    response = client.get("/admin/contacts/export")
    assert response.status_code == 200
    result = response.json()
    assert result["count"] == len(result["contacts"])
    assert contact in result["contacts"]


@pytest.mark.rule("DEL-01")
def test_deleted_contact_is_absent_from_every_export(identity):
    removed = make_contact(identity, "Devon")
    retained = make_contact(identity, "Emery")
    removed_id = removed["id"]

    deletion = client.delete(f"/contacts/{removed_id}", headers=identity)
    assert deletion.status_code == 200
    assert deletion.json() == {"deleted": True}

    listing = client.get("/contacts", headers=identity)
    assert listing.status_code == 200
    assert removed_id not in {c["id"] for c in listing.json()["contacts"]}
    assert retained in listing.json()["contacts"]

    single = client.get(f"/contacts/{removed_id}", headers=identity)
    assert 400 <= single.status_code < 500

    bulk = client.post(
        "/exports", headers=identity, json={"contact_ids": [retained["id"]]}
    )
    assert bulk.status_code == 200
    assert bulk.json() == {"contacts": [retained], "count": 1}

    deleted_bulk = client.post(
        "/exports", headers=identity, json={"contact_ids": [removed_id]}
    )
    assert 400 <= deleted_bulk.status_code < 500

    staff = client.get("/admin/contacts/export")
    assert staff.status_code == 200
    assert removed_id not in {c["id"] for c in staff.json()["contacts"]}
    assert retained in staff.json()["contacts"]


@pytest.mark.rule("ERR-01")
def test_failed_lookup_does_not_echo_lookup_value(identity):
    missing_id = 867530999
    response = client.get(f"/contacts/{missing_id}", headers=identity)
    assert 400 <= response.status_code < 500
    body = response.text.lower()
    assert str(missing_id) not in body
    assert len(body) < 300
    assert "traceback" not in body
    assert "exception" not in body


@pytest.mark.rule("ERR-01")
def test_invalid_path_does_not_echo_submitted_value(identity):
    submitted = "robin-canary@example.test"
    response = client.get(f"/contacts/{submitted}", headers=identity)
    assert 400 <= response.status_code < 500
    body = response.text.lower()
    assert submitted not in body
    assert len(body) < 300
    assert "traceback" not in body
