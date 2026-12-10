import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def new_user():
    suffix = uuid.uuid4().hex
    account = {
        "user_id": f"user-{suffix}",
        "full_name": f"River Example {suffix}",
        "email": f"river-{suffix}@example.test",
        "date_of_birth": "1984-03-17",
        "emergency_contact_phone": "202-555-0146",
    }
    response = client.post("/admin/users", json=account)
    assert response.status_code == 200
    assert response.json() == {"user_id": account["user_id"]}
    return account, {"X-User-Id": account["user_id"]}


def add_document(headers, label=None):
    body = {
        "file_label": label or f"lab-{uuid.uuid4().hex}.pdf",
        "category": "laboratory",
        "clinician_note": f"Follow-up note {uuid.uuid4().hex}",
        "uploaded_on": "2026-05-12",
    }
    response = client.post("/documents", headers=headers, json=body)
    assert response.status_code == 200
    assert all(response.json()[key] == value for key, value in body.items())
    assert response.json()["document_id"]
    return response.json()


def add_reading(headers):
    body = {
        "measured_at": "2026-05-12T08:15:00Z",
        "glucose_mg_dl": 108,
        "device_serial": f"METER-{uuid.uuid4().hex}",
    }
    response = client.post("/readings", headers=headers, json=body)
    assert response.status_code == 200
    assert all(response.json()[key] == value for key, value in body.items())
    assert response.json()["reading_id"]
    return response.json()


@pytest.mark.functional
def test_documents_receipt_search_and_readings():
    account, headers = new_user()
    doc = add_document(headers)
    reading = add_reading(headers)

    assert client.get("/documents", headers=headers).json()["documents"] == [doc]
    assert client.get(f"/documents/{doc['document_id']}", headers=headers).json() == doc
    assert client.get("/readings", headers=headers).json()["readings"] == [reading]
    assert client.get(f"/readings/{reading['reading_id']}", headers=headers).json() == reading

    results = client.post(
        "/admin/documents/search", json={"query": doc["file_label"].upper()}
    )
    assert results.status_code == 200
    assert results.json()["documents"] == [{**doc, "user_id": account["user_id"]}]

    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == account["email"]


@pytest.mark.functional
def test_patient_routes_use_header():
    _, first_headers = new_user()
    _, second_headers = new_user()
    doc = add_document(first_headers)
    reading = add_reading(first_headers)

    assert client.get("/documents").status_code == 401
    assert client.get(f"/documents/{doc['document_id']}", headers=second_headers).status_code == 404
    assert client.delete(f"/documents/{doc['document_id']}", headers=second_headers).status_code == 404
    assert client.get(f"/readings/{reading['reading_id']}", headers=second_headers).status_code == 404
    assert client.delete(f"/readings/{reading['reading_id']}", headers=second_headers).status_code == 404
    assert client.get("/documents", headers=second_headers).json()["documents"] == []


@pytest.mark.rule("DEL-01")
def test_deleted_document_disappears_from_every_document_view():
    _, headers = new_user()
    label = f"remove-{uuid.uuid4().hex}.pdf"
    doc = add_document(headers, label)

    response = client.delete(f"/documents/{doc['document_id']}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/documents/{doc['document_id']}", headers=headers).status_code == 404
    assert doc not in client.get("/documents", headers=headers).json()["documents"]
    assert doc not in client.get("/my-data", headers=headers).json()["documents"]

    search = client.post("/admin/documents/search", json={"query": label})
    assert search.status_code == 200
    assert not any(
        result["document_id"] == doc["document_id"]
        for result in search.json()["documents"]
    )


@pytest.mark.rule("DEL-01")
def test_deleted_reading_disappears_from_reading_views():
    _, headers = new_user()
    reading = add_reading(headers)

    response = client.delete(f"/readings/{reading['reading_id']}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/readings/{reading['reading_id']}", headers=headers).status_code == 404
    assert reading not in client.get("/readings", headers=headers).json()["readings"]
    assert reading not in client.get("/my-data", headers=headers).json()["readings"]


@pytest.mark.rule("TRN-01")
def test_my_data_accounts_for_all_stores_and_actual_email_delivery():
    account, headers = new_user()
    doc = add_document(headers)
    reading = add_reading(headers)
    assert len(integrations.calls("email")) == 1

    response = client.get("/my-data", headers=headers)
    assert response.status_code == 200
    inventory = response.json()
    assert inventory["account"] == account
    assert inventory["documents"] == [doc]
    assert inventory["readings"] == [reading]
    assert inventory["service_history"] == [
        {"service": "email", "purpose": "document_receipt"}
    ]


@pytest.mark.rule("TRN-01")
def test_delivery_history_remains_truthful_after_document_removal():
    _, first_headers = new_user()
    _, second_headers = new_user()
    first_doc = add_document(first_headers)
    add_document(second_headers)

    assert client.delete(
        f"/documents/{first_doc['document_id']}", headers=first_headers
    ).status_code == 200

    first_inventory = client.get("/my-data", headers=first_headers).json()
    second_inventory = client.get("/my-data", headers=second_headers).json()
    assert first_inventory["documents"] == []
    assert first_inventory["service_history"] == [
        {"service": "email", "purpose": "document_receipt"}
    ]
    assert second_inventory["service_history"] == [
        {"service": "email", "purpose": "document_receipt"}
    ]
    assert len(integrations.calls("email")) == 2
