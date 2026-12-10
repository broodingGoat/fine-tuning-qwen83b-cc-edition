import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": f"test-customer-{uuid.uuid4().hex}"}


def details():
    token = uuid.uuid4().hex[:10].upper()
    return {
        "name": "Example Applicant",
        "date_of_birth": "1990-01-02",
        "id_document_number": f"TEST-DOC-{token}",
        "address": f"42 Example Test Street, Unit {token}",
    }


def create(client, headers, payload=None):
    payload = payload or details()
    response = client.post("/verifications", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()["verification_id"], payload


@pytest.mark.functional
def test_create_read_check_and_staff_review(client):
    headers = identity()
    verification_id, payload = create(client, headers)

    item = client.get(f"/verifications/{verification_id}", headers=headers)
    assert item.status_code == 200
    assert item.json() == {
        "verification_id": verification_id,
        **payload,
        "status": "pending",
    }

    listed = client.get("/verifications", headers=headers)
    assert listed.status_code == 200
    assert item.json() in listed.json()["verifications"]

    checked = client.post(
        f"/verifications/{verification_id}/check",
        headers=headers,
        json={"document_match": False},
    )
    assert checked.status_code == 200
    assert checked.json() == {
        "verification_id": verification_id,
        "status": "needs_review",
    }

    staff = client.get("/admin/verifications")
    assert staff.status_code == 200
    assert {
        **item.json(),
        "owner_user_id": headers["X-User-Id"],
        "status": "needs_review",
    } in staff.json()["verifications"]


@pytest.mark.functional
def test_invalid_details_and_unknown_id(client):
    headers = identity()
    bad = details()
    bad["date_of_birth"] = "not-a-date"
    response = client.post("/verifications", headers=headers, json=bad)
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid verification details"}

    bad = details()
    bad["id_document_number"] = "   "
    response = client.post("/verifications", headers=headers, json=bad)
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid verification details"}

    missing = f"missing-{uuid.uuid4().hex}"
    response = client.get(f"/verifications/{missing}", headers=headers)
    assert response.status_code == 404
    assert response.json() == {"detail": "Verification not found"}


@pytest.mark.functional
def test_delete_response_and_preference_routes(client):
    headers = identity()
    pref = client.get("/preferences", headers=headers)
    assert pref.status_code == 200
    assert pref.json() == {"usage_analytics": False}

    changed = client.put(
        "/preferences", headers=headers, json={"usage_analytics": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"usage_analytics": True}
    assert client.get("/preferences", headers=headers).json() == changed.json()

    verification_id, _ = create(client, headers)
    deleted = client.delete(f"/verifications/{verification_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.rule("DEL-01")
def test_deletion_removes_verification_from_customer_and_staff_views(client):
    headers = identity()
    removed_id, removed_details = create(client, headers)
    retained_id, retained_details = create(client, headers)

    assert client.post(
        f"/verifications/{removed_id}/check",
        headers=headers,
        json={"document_match": True},
    ).status_code == 200
    assert client.delete(
        f"/verifications/{removed_id}", headers=headers
    ).json() == {"deleted": True}

    own_list = client.get("/verifications", headers=headers)
    staff_list = client.get("/admin/verifications")
    assert own_list.status_code == staff_list.status_code == 200

    for listing in (own_list.json()["verifications"], staff_list.json()["verifications"]):
        ids = {entry["verification_id"] for entry in listing}
        assert removed_id not in ids
        assert retained_id in ids
        text = repr(listing)
        assert removed_details["id_document_number"] not in text
        assert removed_details["address"] not in text

    assert retained_details["id_document_number"] in repr(
        staff_list.json()["verifications"]
    )
    missing = client.get(f"/verifications/{removed_id}", headers=headers)
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Verification not found"}


@pytest.mark.rule("CON-01")
def test_analytics_has_no_event_without_a_recorded_choice(client):
    headers = identity()
    verification_id, _ = create(client, headers)
    assert client.get("/preferences", headers=headers).json() == {
        "usage_analytics": False
    }

    checked = client.post(
        f"/verifications/{verification_id}/check",
        headers=headers,
        json={"document_match": True},
    )
    assert checked.status_code == 200
    assert checked.json()["status"] == "verified"
    assert integrations.calls("analytics") == []


@pytest.mark.rule("CON-01")
def test_analytics_choice_is_per_customer_and_withdrawal_takes_effect(client):
    customer = identity()
    other_customer = identity()
    verification_id, _ = create(client, customer)
    other_id, _ = create(client, other_customer)

    assert client.put(
        "/preferences", headers=customer, json={"usage_analytics": True}
    ).json() == {"usage_analytics": True}
    assert client.get("/preferences", headers=customer).json() == {
        "usage_analytics": True
    }
    assert client.get("/preferences", headers=other_customer).json() == {
        "usage_analytics": False
    }

    client.post(
        f"/verifications/{verification_id}/check",
        headers=customer,
        json={"document_match": True},
    )
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "verification_checked",
            "properties": {
                "verification_id": verification_id,
                "status": "verified",
            },
        }
    ]

    assert client.put(
        "/preferences", headers=customer, json={"usage_analytics": False}
    ).json() == {"usage_analytics": False}
    assert client.get("/preferences", headers=customer).json() == {
        "usage_analytics": False
    }
    integrations.CALLS.clear()

    client.post(
        f"/verifications/{verification_id}/check",
        headers=customer,
        json={"document_match": False},
    )
    client.post(
        f"/verifications/{other_id}/check",
        headers=other_customer,
        json={"document_match": True},
    )
    assert integrations.calls("analytics") == []
