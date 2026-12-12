import uuid

import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


def headers():
    return {"X-User-Id": "operator-" + uuid.uuid4().hex}


def create(h, **fields):
    data = {"employee_id": "EMP-" + uuid.uuid4().hex[:10], "salary": 54000}
    data.update(fields)
    response = client.post("/exports", json=data, headers=h)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], data


def error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)


@pytest.mark.functional
def test_defaults_full_create_patch_and_listing():
    h = headers()
    export_id, original = create(h)
    url = f"/exports/{export_id}"

    response = client.get(url, headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "id": export_id, "employee_id": original["employee_id"],
        "salary": 54000, "approved": False, "tax_id": "", "state": "draft",
    }

    other_id, complete = create(h, approved=True, tax_id="TIN-555-0109")
    response = client.get(f"/exports/{other_id}", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "id": other_id, "employee_id": complete["employee_id"],
        "salary": 54000, "approved": True,
        "tax_id": "TIN-555-0109", "state": "draft",
    }

    response = client.patch(url, json={"salary": 61000}, headers=h)
    assert response.status_code == 200
    changed = response.json()
    assert changed == {
        "id": export_id, "employee_id": original["employee_id"],
        "salary": 61000, "approved": False, "tax_id": "", "state": "draft",
    }
    response = client.patch(url, json={}, headers=h)
    assert response.status_code == 200
    assert response.json() == changed

    response = client.get("/exports", headers=h)
    assert response.status_code == 200
    assert isinstance(response.json()["exports"], list)
    entries = [entry for entry in response.json()["exports"]
               if entry["id"] == export_id]
    assert len(entries) == 1
    assert entries[0]["employee_id"] == original["employee_id"]
    assert entries[0]["state"] == "draft"


@pytest.mark.functional
def test_parts_and_final_precondition():
    h = headers()
    export_id, _ = create(h)
    url = f"/exports/{export_id}"
    response = client.post(
        url + "/parts-requests",
        json={"items": [
            {"part_code": "PAPER-A4", "quantity": 2},
            {"part_code": "INK-BLK", "quantity": 3},
        ]}, headers=h,
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id", "export_id", "total"}
    assert isinstance(response.json()["id"], int)
    assert response.json()["export_id"] == export_id
    assert response.json()["total"] == 5

    response = client.patch(url, json={"state": "final"}, headers=h)
    assert response.status_code == 200
    assert response.json()["state"] == "final"
    error(client.post(
        url + "/parts-requests",
        json={"items": [{"part_code": "PAPER-A4", "quantity": 1}]},
        headers=h,
    ), 409)


@pytest.mark.functional
def test_bad_input_and_unknown_ids():
    h = headers()
    error(client.post("/exports", json={"employee_id": "EMP-1"}, headers=h), 400)
    error(client.post(
        "/exports", json={"employee_id": "EMP-1", "salary": "54000"}, headers=h,
    ), 400)
    error(client.post(
        "/exports", json={"employee_id": "EMP-1", "salary": 1,
                          "approved": "yes"}, headers=h,
    ), 400)

    export_id, _ = create(h)
    url = f"/exports/{export_id}"
    error(client.patch(url, json={"salary": "more"}, headers=h), 400)
    error(client.patch(url, json={"state": "queued"}, headers=h), 422)
    error(client.post(
        url + "/parts-requests",
        json={"items": [{"part_code": "INK", "quantity": 0}]}, headers=h,
    ), 400)
    error(client.post(
        url + "/parts-requests",
        json={"items": [{"part_code": "INK", "quantity": "2"}]}, headers=h,
    ), 400)
    error(client.post(url + "/parts-requests", json={}, headers=h), 400)

    unknown = "/exports/987654321"
    error(client.get(unknown, headers=h), 404)
    error(client.patch(unknown, json={}, headers=h), 404)
    error(client.post(
        unknown + "/parts-requests",
        json={"items": [{"part_code": "INK", "quantity": 1}]}, headers=h,
    ), 404)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_supplied_values():
    h = headers()
    export_id, _ = create(h, tax_id="TIN-555-0188")
    marker = "TIN-ERR-555-0199@example.test"
    response = client.patch(
        f"/exports/{export_id}", json={"state": marker}, headers=h,
    )
    error(response, 422)
    text = response.text.lower()
    assert marker.lower() not in text
    assert "traceback" not in text
    assert "exception" not in text
    assert "TIN-555-0188" not in response.text


@pytest.mark.rule("MIN-01")
def test_listing_uses_its_summary_fields():
    h = headers()
    export_id, data = create(
        h, salary=73421, tax_id="TIN-555-0173", approved=True,
    )
    response = client.get("/exports", headers=h)
    assert response.status_code == 200
    entries = [x for x in response.json()["exports"] if x["id"] == export_id]
    assert entries == [{
        "id": export_id, "employee_id": data["employee_id"], "state": "draft",
    }]
    assert "TIN-555-0173" not in response.text
    assert "73421" not in response.text
