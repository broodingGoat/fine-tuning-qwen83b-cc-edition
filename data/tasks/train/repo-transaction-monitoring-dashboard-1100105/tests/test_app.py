import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def sample(**changes):
    tag = uuid.uuid4().hex[:10]
    data = {
        "customer_name": f"Example Customer {tag}",
        "customer_email": f"customer-{tag}@example.test",
        "contact_phone": "202-555-0147",
        "transaction_reference": f"TX-{tag}",
        "amount": 217.50,
        "past_screening_results": [f"Earlier review {tag}: clear"],
        "screening_note": f"Analyst note {tag}",
    }
    data.update(changes)
    return data


def seed(owner, **changes):
    payload = sample(**changes)
    response = client.post("/admin/cases", json={"owner_id": owner, **payload})
    assert response.status_code == 200, response.text
    return response.json()["case_id"], payload


def inventory_case(case_id):
    response = client.get("/admin/cases")
    assert response.status_code == 200, response.text
    return next(
        (case for case in response.json()["cases"] if case["case_id"] == case_id),
        None,
    )


@pytest.mark.functional
def test_create_list_and_read_case():
    owner = f"analyst-{uuid.uuid4().hex}"
    data = sample()
    response = client.post("/cases", headers={"X-User-Id": owner}, json=data)
    assert response.status_code == 200, response.text
    case_id = response.json()["case_id"]
    assert isinstance(case_id, int)

    listing = client.get("/cases", headers={"X-User-Id": owner})
    assert listing.status_code == 200
    assert {
        "case_id": case_id,
        "customer_name": data["customer_name"],
        "transaction_reference": data["transaction_reference"],
        "amount": data["amount"],
    } in listing.json()["cases"]

    detail = client.get(f"/cases/{case_id}", headers={"X-User-Id": owner})
    assert detail.status_code == 200
    assert detail.json() == {"case_id": case_id, "owner_id": owner, **data}
    assert inventory_case(case_id) == detail.json()


@pytest.mark.functional
def test_update_screenings_and_delete_case():
    owner = f"analyst-{uuid.uuid4().hex}"
    case_id, data = seed(owner)
    new_results = ["Second pass: matched reference", "Manual review: clear"]
    update = client.patch(
        f"/cases/{case_id}",
        headers={"X-User-Id": owner},
        json={
            "screening_note": "Reviewed transaction sequence",
            "past_screening_results": new_results,
        },
    )
    assert update.status_code == 200, update.text
    assert update.json() == {
        "case_id": case_id,
        "owner_id": owner,
        **data,
        "screening_note": "Reviewed transaction sequence",
        "past_screening_results": new_results,
    }

    screenings = client.get(
        f"/cases/{case_id}/screenings", headers={"X-User-Id": owner}
    )
    assert screenings.status_code == 200
    assert screenings.json() == {"past_screening_results": new_results}

    deleted = client.delete(f"/cases/{case_id}", headers={"X-User-Id": owner})
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.rule("ACC-01")
def test_other_analyst_cannot_list_read_or_reach_screening_history():
    owner = f"analyst-{uuid.uuid4().hex}"
    stranger = f"analyst-{uuid.uuid4().hex}"
    case_id, data = seed(owner)
    stranger_case_id, _ = seed(stranger)
    headers = {"X-User-Id": stranger}

    listing = client.get("/cases", headers=headers)
    assert listing.status_code == 200
    ids = [item["case_id"] for item in listing.json()["cases"]]
    assert stranger_case_id in ids
    assert case_id not in ids

    for path in (f"/cases/{case_id}", f"/cases/{case_id}/screenings"):
        response = client.get(path, headers=headers)
        assert response.status_code in (403, 404)
        assert data["customer_name"] not in response.text
        assert data["screening_note"] not in response.text
        assert data["past_screening_results"][0] not in response.text


@pytest.mark.rule("ACC-01")
def test_other_analyst_cannot_edit_or_delete_a_case():
    owner = f"analyst-{uuid.uuid4().hex}"
    stranger = f"analyst-{uuid.uuid4().hex}"
    case_id, original = seed(owner)
    headers = {"X-User-Id": stranger}

    changed = client.patch(
        f"/cases/{case_id}",
        headers=headers,
        json={
            "screening_note": "Unauthorized change",
            "past_screening_results": ["Unauthorized result"],
        },
    )
    assert changed.status_code in (403, 404)

    removed = client.delete(f"/cases/{case_id}", headers=headers)
    assert removed.status_code in (403, 404)

    detail = client.get(f"/cases/{case_id}", headers={"X-User-Id": owner})
    assert detail.status_code == 200
    assert detail.json()["screening_note"] == original["screening_note"]
    assert detail.json()["past_screening_results"] == original[
        "past_screening_results"
    ]
    assert inventory_case(case_id) is not None


@pytest.mark.rule("DEL-01")
def test_deleted_case_disappears_from_analyst_and_operations_inventory():
    owner = f"analyst-{uuid.uuid4().hex}"
    case_id, data = seed(owner)
    keep_id, _ = seed(owner)
    assert inventory_case(case_id)["customer_email"] == data["customer_email"]

    response = client.delete(
        f"/cases/{case_id}", headers={"X-User-Id": owner}
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    assert inventory_case(case_id) is None
    assert inventory_case(keep_id) is not None
    listing = client.get("/cases", headers={"X-User-Id": owner})
    assert listing.status_code == 200
    assert case_id not in [item["case_id"] for item in listing.json()["cases"]]
    for path in (f"/cases/{case_id}", f"/cases/{case_id}/screenings"):
        result = client.get(path, headers={"X-User-Id": owner})
        assert result.status_code in (403, 404)
