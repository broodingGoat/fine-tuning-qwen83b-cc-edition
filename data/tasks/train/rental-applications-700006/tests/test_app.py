import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def identity():
    return f"resident-{uuid.uuid4().hex}"


def headers(owner):
    return {"X-User-Id": owner}


def seed(owner, name=None):
    name = name or f"Mara Example {uuid.uuid4().hex[:8]}"
    data = {
        "owner_id": owner,
        "name": name,
        "income": 72000,
        "prior_addresses": ["17 Cedar Lane, Testville", "8 Birch Road, Testville"],
        "contact_phone": "202-555-0147",
        "leasing_notes": "Ask about the May move-in date",
    }
    response = client.post("/admin/applications", json=data)
    assert response.status_code == 200, response.text
    return response.json()["id"], data


@pytest.mark.functional
def test_create_list_detail_and_ordered_bulk_export():
    owner = identity()
    first, a = seed(owner)
    second, b = seed(owner, "Noah Example")
    listed = client.get("/applications", headers=headers(owner))
    assert listed.status_code == 200
    assert {"id": first, "name": a["name"]} in listed.json()["applications"]
    assert {"id": second, "name": b["name"]} in listed.json()["applications"]

    detail = client.get(f"/applications/{first}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json()["prior_addresses"] == a["prior_addresses"]
    assert detail.json()["contact_phone"] == a["contact_phone"]

    exported = client.post(
        "/applications/export",
        headers=headers(owner),
        json={"application_ids": [second, first]},
    )
    assert exported.status_code == 200
    rows = exported.json()["applications"]
    assert [row["id"] for row in rows] == [second, first]
    assert [row["name"] for row in rows] == [b["name"], a["name"]]
    assert [row["income"] for row in rows] == [b["income"], a["income"]]


@pytest.mark.functional
def test_export_unknown_id_is_not_a_partial_success():
    owner = identity()
    existing, _ = seed(owner)
    response = client.post(
        "/applications/export",
        headers=headers(owner),
        json={"application_ids": [existing, 999999999]},
    )
    assert response.status_code in (400, 404)
    assert "applications" not in response.json()


@pytest.mark.rule("ACC-01")
def test_resident_cannot_reach_another_residents_application_by_any_route():
    owner, other = identity(), identity()
    mine, my_data = seed(owner)
    theirs, their_data = seed(other, "Other Resident")
    assert client.get(f"/applications/{theirs}", headers=headers(owner)).status_code in (
        403, 404
    )

    listing = client.get("/applications", headers=headers(owner))
    assert listing.status_code == 200
    assert mine in [row["id"] for row in listing.json()["applications"]]
    assert theirs not in [row["id"] for row in listing.json()["applications"]]

    for ids in ([theirs], [mine, theirs]):
        response = client.post(
            "/applications/export",
            headers=headers(owner),
            json={"application_ids": ids},
        )
        assert response.status_code in (403, 404)
        assert their_data["name"] not in response.text
        assert their_data["contact_phone"] not in response.text

    own = client.post(
        "/applications/export",
        headers=headers(owner),
        json={"application_ids": [mine]},
    )
    assert own.status_code == 200
    assert own.json()["applications"][0]["name"] == my_data["name"]


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_application_values_or_invalid_input():
    owner = identity()
    canary_name = "Mara Errorcanary Example"
    existing, data = seed(owner, canary_name)

    missing = client.post(
        "/applications/export",
        headers=headers(owner),
        json={"application_ids": [existing, 999999999]},
    )
    assert missing.status_code in (400, 404)
    for value in (canary_name, data["contact_phone"], data["leasing_notes"]):
        assert value not in missing.text
    assert "Traceback" not in missing.text
    assert "KeyError" not in missing.text

    invalid = client.post(
        "/admin/applications",
        json={**data, "income": "INCOME_INPUT_CANARY_555"},
    )
    assert invalid.status_code in (400, 422)
    assert "INCOME_INPUT_CANARY_555" not in invalid.text
    assert "Traceback" not in invalid.text


@pytest.mark.rule("MIN-01")
def test_list_and_income_export_return_their_specified_fields_only():
    owner = identity()
    application_id, data = seed(owner)
    listing = client.get("/applications", headers=headers(owner))
    assert listing.status_code == 200
    row = next(
        row for row in listing.json()["applications"] if row["id"] == application_id
    )
    assert set(row) == {"id", "name"}

    exported = client.post(
        "/applications/export",
        headers=headers(owner),
        json={"application_ids": [application_id]},
    )
    assert exported.status_code == 200
    row = exported.json()["applications"][0]
    assert set(row) == {"id", "name", "income"}
    assert row["name"] == data["name"]
    for value in (*data["prior_addresses"], data["contact_phone"], data["leasing_notes"]):
        assert value not in exported.text

    detail = client.get(f"/applications/{application_id}", headers=headers(owner))
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "id", "name", "income", "prior_addresses", "contact_phone"
    }
    assert data["leasing_notes"] not in detail.text
