import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture
def users():
    token = uuid.uuid4().hex
    return {
        "alice": {"X-User-Id": f"alice-{token}"},
        "bob": {"X-User-Id": f"bob-{token}"},
    }


def details(tag):
    return {
        "full_name": f"Example {tag}",
        "street_address": f"42 {tag} Street",
        "city": f"Testville {tag}",
        "occupation": f"Engineer {tag}",
        "income_source": f"Salary {tag}",
        "tax_residency": f"Country {tag}",
        "contact_email": f"{tag.lower()}@example.test",
        "callback_phone": "202-555-0142",
    }


def create(headers, tag):
    response = client.post("/profile-updates", headers=headers, json=details(tag))
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_draft_edit_submit_and_remove(users):
    headers = users["alice"]
    original = details("Workflow")
    response = client.post("/profile-updates", headers=headers, json=original)
    assert response.status_code == 200
    record_id = response.json()["id"]
    assert response.json() == {"id": record_id, "status": "draft"}

    listing = client.get("/profile-updates", headers=headers)
    assert listing.status_code == 200
    row = next(row for row in listing.json() if row["id"] == record_id)
    assert row["full_name"] == original["full_name"]
    assert row["city"] == original["city"]
    assert row["status"] == "draft"

    view = client.get(f"/profile-updates/{record_id}", headers=headers)
    assert view.status_code == 200
    assert view.json() == {"id": record_id, "status": "draft", **original}

    edit = client.patch(
        f"/profile-updates/{record_id}",
        headers=headers,
        json={"city": "New Testville", "occupation": "Designer"},
    )
    assert edit.status_code == 200
    assert edit.json() == {"id": record_id, "status": "draft"}
    changed = client.get(f"/profile-updates/{record_id}", headers=headers).json()
    assert changed["city"] == "New Testville"
    assert changed["occupation"] == "Designer"
    assert changed["income_source"] == original["income_source"]

    submitted = client.post(f"/profile-updates/{record_id}/submit", headers=headers)
    assert submitted.status_code == 200
    assert submitted.json() == {"id": record_id, "status": "submitted"}

    removed = client.delete(f"/profile-updates/{record_id}", headers=headers)
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}
    assert client.get(f"/profile-updates/{record_id}", headers=headers).status_code >= 400
    assert not any(
        row["id"] == record_id
        for row in client.get("/profile-updates", headers=headers).json()
    )


@pytest.mark.rule("ACC-01")
def test_record_ids_do_not_grant_another_customer_access(users):
    owner, other = users["alice"], users["bob"]
    record_id = create(owner, "OwnerOnly")

    rows = client.get("/profile-updates", headers=other)
    assert rows.status_code == 200
    assert not any(row["id"] == record_id for row in rows.json())

    attempts = [
        client.get(f"/profile-updates/{record_id}", headers=other),
        client.patch(
            f"/profile-updates/{record_id}",
            headers=other,
            json={"city": "Changed"},
        ),
        client.post(f"/profile-updates/{record_id}/submit", headers=other),
        client.delete(f"/profile-updates/{record_id}", headers=other),
    ]
    assert all(response.status_code >= 400 for response in attempts)

    owner_view = client.get(f"/profile-updates/{record_id}", headers=owner)
    assert owner_view.status_code == 200
    assert owner_view.json()["city"] == details("OwnerOnly")["city"]
    assert owner_view.json()["status"] == "draft"


@pytest.mark.rule("MIN-01")
def test_each_response_matches_its_screen(users):
    headers = users["alice"]
    payload = details("SmallResponse")
    created = client.post("/profile-updates", headers=headers, json=payload)
    assert created.status_code == 200
    record_id = created.json()["id"]
    assert set(created.json()) == {"id", "status"}

    rows = client.get("/profile-updates", headers=headers)
    assert rows.status_code == 200
    row = next(row for row in rows.json() if row["id"] == record_id)
    assert set(row) == {"id", "full_name", "city", "status"}

    detail = client.get(f"/profile-updates/{record_id}", headers=headers)
    assert detail.status_code == 200
    assert set(detail.json()) == {"id", "status", *payload}

    edited = client.patch(
        f"/profile-updates/{record_id}",
        headers=headers,
        json={"callback_phone": "202-555-0199"},
    )
    assert edited.status_code == 200
    assert set(edited.json()) == {"id", "status"}

    submitted = client.post(f"/profile-updates/{record_id}/submit", headers=headers)
    assert submitted.status_code == 200
    assert set(submitted.json()) == {"id", "status"}
