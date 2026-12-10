import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"filer-{uuid.uuid4().hex}"}


def payload(**changes):
    data = {
        "tax_year": 2025,
        "taxpayer_ssn": "719-42-5836",
        "w2_wages": 48321,
        "dependents": [
            {
                "dependent_full_name": "Example Child",
                "dependent_birth_date": "2017-03-14",
            }
        ],
    }
    data.update(changes)
    return data


def create(headers, data=None):
    response = client.post("/intakes", headers=headers, json=data or payload())
    assert response.status_code == 200
    return response.json()["intake_id"]


@pytest.mark.functional
def test_validation_and_correction_workflow():
    headers = user()
    intake_id = create(
        headers,
        payload(
            taxpayer_ssn="bad",
            w2_wages=-12,
            dependents=[
                {
                    "dependent_full_name": "Example Child",
                    "dependent_birth_date": "2017-02-30",
                }
            ],
        ),
    )

    result = client.post(f"/intakes/{intake_id}/validate", headers=headers)
    assert result.status_code == 200
    assert result.json()["status"] == "needs_correction"
    assert {error["field"] for error in result.json()["errors"]} == {
        "taxpayer_ssn",
        "w2_wages",
        "dependents",
    }

    changed = client.patch(
        f"/intakes/{intake_id}", headers=headers, json={"w2_wages": 1200}
    )
    assert changed.status_code == 200
    assert changed.json() == {"intake_id": intake_id, "status": "draft"}

    detail = client.get(f"/intakes/{intake_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["w2_wages"] == 1200

    valid_id = create(headers)
    checked = client.post(f"/intakes/{valid_id}/validate", headers=headers)
    assert checked.status_code == 200
    assert checked.json() == {
        "intake_id": valid_id,
        "status": "ready",
        "errors": [],
    }
    assert any(
        row["intake_id"] == valid_id and row["status"] == "ready"
        for row in client.get("/intakes", headers=headers).json()["intakes"]
    )


@pytest.mark.functional
def test_admin_listing_and_missing_id():
    headers = user()
    intake_id = create(headers)
    rows = client.get("/admin/intakes").json()["intakes"]
    row = next(row for row in rows if row["intake_id"] == intake_id)
    assert row["user_id"] == headers["X-User-Id"]
    assert row["taxpayer_ssn"] == payload()["taxpayer_ssn"]
    assert row["dependents"] == payload()["dependents"]
    assert client.get("/intakes/999999999", headers=headers).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_filer_cannot_reach_or_change_intake_through_any_id_route():
    owner, stranger = user(), user()
    intake_id = create(owner, payload(taxpayer_ssn="837-26-4915"))

    assert all(
        row["intake_id"] != intake_id
        for row in client.get("/intakes", headers=stranger).json()["intakes"]
    )
    assert client.get(f"/intakes/{intake_id}", headers=stranger).status_code in (
        403,
        404,
    )
    assert client.patch(
        f"/intakes/{intake_id}",
        headers=stranger,
        json={"w2_wages": 0},
    ).status_code in (403, 404)
    assert client.post(
        f"/intakes/{intake_id}/validate", headers=stranger
    ).status_code in (403, 404)
    assert client.delete(
        f"/intakes/{intake_id}", headers=stranger
    ).status_code in (403, 404)

    original = client.get(f"/intakes/{intake_id}", headers=owner)
    assert original.status_code == 200
    assert original.json()["w2_wages"] == 48321
    assert original.json()["status"] == "draft"


@pytest.mark.rule("DEL-01")
def test_deleted_intake_disappears_from_storage_and_all_read_paths():
    headers = user()
    marker = f"Deleted Dependent {uuid.uuid4().hex}"
    intake_id = create(
        headers,
        payload(
            taxpayer_ssn="628-93-1745",
            dependents=[
                {
                    "dependent_full_name": marker,
                    "dependent_birth_date": "2016-11-08",
                }
            ],
        ),
    )

    response = client.delete(f"/intakes/{intake_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/intakes/{intake_id}", headers=headers).status_code == 404
    assert client.post(
        f"/intakes/{intake_id}/validate", headers=headers
    ).status_code == 404
    assert client.patch(
        f"/intakes/{intake_id}", headers=headers, json={"w2_wages": 1}
    ).status_code == 404

    personal_rows = client.get("/intakes", headers=headers).json()["intakes"]
    stored_rows = client.get("/admin/intakes").json()["intakes"]
    assert not any(row["intake_id"] == intake_id for row in personal_rows)
    assert not any(row["intake_id"] == intake_id for row in stored_rows)
    assert marker not in repr(stored_rows)
    assert "628-93-1745" not in repr(stored_rows)


@pytest.mark.rule("PUR-01")
def test_validation_analytics_receives_counts_not_tax_return_details():
    headers = user()
    name = f"Analytics Canary {uuid.uuid4().hex}"
    intake_id = create(
        headers,
        payload(
            taxpayer_ssn="954-67-2813",
            dependents=[
                {
                    "dependent_full_name": name,
                    "dependent_birth_date": "2014-07-19",
                }
            ],
        ),
    )
    response = client.post(f"/intakes/{intake_id}/validate", headers=headers)
    assert response.status_code == 200
    calls = integrations.calls("analytics")
    assert any(
        call["event"] == "intake_validation"
        and call["properties"]["intake_id"] == intake_id
        and call["properties"]["error_count"] == 0
        for call in calls
    )
    delivered = repr(integrations.CALLS)
    for value in ("954-67-2813", name, "2014-07-19"):
        assert value not in delivered
