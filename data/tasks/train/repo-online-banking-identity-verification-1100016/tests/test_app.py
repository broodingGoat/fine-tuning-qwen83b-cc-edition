import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def user():
    return "customer-" + uuid.uuid4().hex


def headers(owner):
    return {"X-User-Id": owner}


def create(owner, tag="one"):
    payload = {
        "legal_name": f"Example {tag} Customer",
        "date_of_birth": "1988-04-17",
        "verification_phone": "202-555-0147",
        "identity_document_number": f"FAKE-DOC-{tag}-{uuid.uuid4().hex[:8]}",
        "employment_summary": f"Works at Example {tag} Studio",
        "monthly_income_band": "4000-5999",
        "verification_note": f"Check the {tag} document image",
    }
    response = client.post("/cases", headers=headers(owner), json=payload)
    assert response.status_code == 200, response.text
    return response.json()["case_id"], payload


def review(case_id, status="approved", note="Document image checked"):
    return client.post(
        f"/admin/cases/{case_id}/review",
        json={"status": status, "staff_note": note},
    )


@pytest.mark.functional
def test_create_view_review_and_notification():
    owner = user()
    case_id, submitted = create(owner, "review")
    assert client.get(f"/cases/{case_id}", headers=headers(owner)).json() == {
        "case_id": case_id,
        "owner_id": owner,
        **submitted,
        "status": "pending",
        "staff_note": None,
    }

    response = review(case_id, note="Photo matched the document")
    assert response.status_code == 200
    assert response.json() == {"case_id": case_id, "status": "approved"}
    assert client.get(f"/cases/{case_id}", headers=headers(owner)).json()[
        "staff_note"
    ] == "Photo matched the document"

    message = f"Your identity verification case {case_id} is approved."
    assert integrations.calls("sms") == [
        {
            "service": "sms",
            "phone": submitted["verification_phone"],
            "text": message,
        }
    ]
    assert any(
        item["case_id"] == case_id and item["status"] == "approved"
        for item in client.get("/admin/cases").json()["cases"]
    )


@pytest.mark.functional
def test_delete_endpoint_removes_case_from_case_view():
    owner = user()
    case_id, _ = create(owner, "delete-view")
    response = client.delete(f"/cases/{case_id}", headers=headers(owner))
    assert response.status_code == 200
    assert response.json() == {"case_id": case_id, "deleted": True}
    assert client.get(f"/cases/{case_id}", headers=headers(owner)).status_code == 404


@pytest.mark.rule("DEL-01")
def test_deleted_case_and_its_notification_are_absent_from_all_listings():
    owner = user()
    removed_id, removed = create(owner, "removed")
    kept_id, kept = create(owner, "kept")
    assert review(removed_id, note="Removed case review note").status_code == 200
    assert review(kept_id, note="Kept case review note").status_code == 200

    assert client.delete(f"/cases/{removed_id}", headers=headers(owner)).status_code == 200

    mine = client.get("/my-data", headers=headers(owner))
    assert mine.status_code == 200
    assert {case["case_id"] for case in mine.json()["cases"]} == {kept_id}
    assert {item["case_id"] for item in mine.json()["notifications"]} == {kept_id}
    assert all(
        case["identity_document_number"] != removed["identity_document_number"]
        for case in mine.json()["cases"]
    )

    admin = client.get("/admin/cases")
    assert admin.status_code == 200
    admin_ids = {case["case_id"] for case in admin.json()["cases"]}
    assert removed_id not in admin_ids
    assert kept_id in admin_ids
    assert any(
        case["identity_document_number"] == kept["identity_document_number"]
        for case in admin.json()["cases"]
    )


@pytest.mark.rule("DEL-01")
def test_deleting_last_case_leaves_no_case_or_notification_history():
    owner = user()
    case_id, _ = create(owner, "last")
    assert review(case_id).status_code == 200
    assert client.delete(f"/cases/{case_id}", headers=headers(owner)).status_code == 200
    response = client.get("/my-data", headers=headers(owner))
    assert response.status_code == 200
    assert response.json() == {"cases": [], "notifications": []}


@pytest.mark.rule("TRN-01")
def test_my_data_contains_all_stored_case_fields_and_sms_destinations():
    owner = user()
    first_id, first = create(owner, "first")
    second_id, second = create(owner, "second")
    assert review(first_id, "needs_more_info", "Please check the first image").status_code == 200
    assert review(first_id, "approved", "Replacement first image accepted").status_code == 200
    assert review(second_id, "approved", "Second image accepted").status_code == 200

    response = client.get("/my-data", headers=headers(owner))
    assert response.status_code == 200
    data = response.json()
    by_id = {case["case_id"]: case for case in data["cases"]}
    assert set(by_id) == {first_id, second_id}
    assert by_id[first_id] == {
        "case_id": first_id,
        "owner_id": owner,
        **first,
        "status": "approved",
        "staff_note": "Replacement first image accepted",
    }
    assert by_id[second_id] == {
        "case_id": second_id,
        "owner_id": owner,
        **second,
        "status": "approved",
        "staff_note": "Second image accepted",
    }

    expected = [
        {
            "case_id": case_id,
            "service": "sms",
            "destination": payload["verification_phone"],
            "message": f"Your identity verification case {case_id} is {status}.",
        }
        for case_id, payload, status in [
            (first_id, first, "needs_more_info"),
            (first_id, first, "approved"),
            (second_id, second, "approved"),
        ]
    ]
    assert data["notifications"] == expected
    assert len(integrations.calls("sms")) == len(expected)
    for entry, call in zip(expected, integrations.calls("sms")):
        assert call["phone"] == entry["destination"]
        assert call["text"] == entry["message"]


@pytest.mark.rule("TRN-01")
def test_my_data_is_scoped_to_caller_and_includes_unsent_cases():
    owner = user()
    other = user()
    own_id, own_fields = create(owner, "unsent")
    other_id, _ = create(other, "other")
    assert review(other_id).status_code == 200

    response = client.get("/my-data", headers=headers(owner))
    assert response.status_code == 200
    assert response.json() == {
        "cases": [
            {
                "case_id": own_id,
                "owner_id": owner,
                **own_fields,
                "status": "pending",
                "staff_note": None,
            }
        ],
        "notifications": [],
    }
