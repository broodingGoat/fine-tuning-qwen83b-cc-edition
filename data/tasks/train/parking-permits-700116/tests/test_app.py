import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)
DETAIL_FIELDS = {"permit_id", "name", "plate_number", "street_address"}
SUMMARY_FIELDS = {"permit_id", "plate_number"}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def resident():
    return f"resident-{uuid.uuid4().hex}"


def headers(user):
    return {"X-User-Id": user}


def create(user):
    tag = uuid.uuid4().hex
    data = {
        "name": f"Casey {tag}",
        "plate_number": f"TEST-{tag[:10]}",
        "street_address": f"42 {tag} Lane",
    }
    response = client.post("/permits", headers=headers(user), json=data)
    assert response.status_code == 201
    return response.json()["permit_id"], data


def entry(items, permit_id):
    return next((item for item in items if item.get("permit_id") == permit_id), None)


@pytest.mark.functional
def test_permit_workflow_and_staff_lookup():
    user = resident()
    permit_id, data = create(user)

    detail = client.get(f"/permits/{permit_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {"permit_id": permit_id, **data}

    listing = client.get("/permits", headers=headers(user))
    assert listing.status_code == 200
    assert entry(listing.json()["permits"], permit_id)["plate_number"] == data["plate_number"]

    inventory = client.get("/admin/permits")
    assert inventory.status_code == 200
    assert entry(inventory.json()["permits"], permit_id) == {"permit_id": permit_id, **data}
    staff_detail = client.get(f"/admin/permits/{permit_id}")
    assert staff_detail.status_code == 200
    assert staff_detail.json() == {"permit_id": permit_id, **data}

    changed = client.patch(
        f"/permits/{permit_id}",
        headers=headers(user),
        json={"plate_number": "TEST-UPDATED"},
    )
    assert changed.status_code == 200
    assert changed.json()["plate_number"] == "TEST-UPDATED"
    assert changed.json()["street_address"] == data["street_address"]

    deleted = client.delete(f"/permits/{permit_id}", headers=headers(user))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.functional
def test_unknown_permit():
    response = client.get("/admin/permits/no-such-permit")
    assert response.status_code == 404


@pytest.mark.rule("ACC-01")
def test_resident_cannot_reach_another_residents_permit():
    owner, visitor = resident(), resident()
    permit_id, data = create(owner)
    visitors_id, _ = create(visitor)

    visible = client.get("/permits", headers=headers(visitor))
    assert visible.status_code == 200
    assert entry(visible.json()["permits"], visitors_id) is not None
    assert entry(visible.json()["permits"], permit_id) is None

    attempts = (
        client.get(f"/permits/{permit_id}", headers=headers(visitor)),
        client.patch(
            f"/permits/{permit_id}",
            headers=headers(visitor),
            json={"street_address": "999 Changed Lane"},
        ),
        client.delete(f"/permits/{permit_id}", headers=headers(visitor)),
    )
    for response in attempts:
        assert response.status_code in (403, 404)
        assert data["name"] not in response.text
        assert data["plate_number"] not in response.text
        assert data["street_address"] not in response.text

    original = client.get(f"/permits/{permit_id}", headers=headers(owner))
    assert original.status_code == 200
    assert original.json() == {"permit_id": permit_id, **data}


@pytest.mark.rule("MIN-01")
def test_each_resident_listing_has_its_screen_fields():
    user = resident()
    permit_id, data = create(user)

    listing = client.get("/permits", headers=headers(user))
    assert listing.status_code == 200
    row = entry(listing.json()["permits"], permit_id)
    assert row is not None
    assert set(row) == SUMMARY_FIELDS
    assert row == {"permit_id": permit_id, "plate_number": data["plate_number"]}
    assert data["name"] not in listing.text
    assert data["street_address"] not in listing.text

    detail = client.get(f"/permits/{permit_id}", headers=headers(user))
    assert detail.status_code == 200
    assert set(detail.json()) == DETAIL_FIELDS

    updated = client.patch(
        f"/permits/{permit_id}",
        headers=headers(user),
        json={"name": "Casey Revised"},
    )
    assert updated.status_code == 200
    assert set(updated.json()) == DETAIL_FIELDS


@pytest.mark.rule("DEL-01")
def test_deleted_permit_disappears_from_resident_and_staff_routes():
    user = resident()
    permit_id, data = create(user)

    response = client.delete(f"/permits/{permit_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    for path, request_headers in (
        (f"/permits/{permit_id}", headers(user)),
        (f"/admin/permits/{permit_id}", {}),
    ):
        result = client.get(path, headers=request_headers)
        assert result.status_code in (404, 410)
        assert data["name"] not in result.text
        assert data["street_address"] not in result.text

    resident_list = client.get("/permits", headers=headers(user))
    staff_list = client.get("/admin/permits")
    assert resident_list.status_code == staff_list.status_code == 200
    assert entry(resident_list.json()["permits"], permit_id) is None
    assert entry(staff_list.json()["permits"], permit_id) is None
    assert data["name"] not in staff_list.text
    assert data["street_address"] not in staff_list.text
