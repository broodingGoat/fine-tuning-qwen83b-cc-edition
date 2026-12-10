import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def user():
    return {"X-User-Id": f"worker-{uuid.uuid4().hex}"}


def create(client, headers, **changes):
    data = {
        "household_size": 3,
        "income": 37642,
        "address": f"{uuid.uuid4().hex} Example Lane",
        "contact_phone": "202-555-0176",
    }
    data.update(changes)
    response = client.post("/households", headers=headers, json=data)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_intake_update_eligibility_and_validation(client):
    headers = user()
    row = create(client, headers)
    assert set(row) == {
        "id", "household_size", "income", "address", "contact_phone"
    }
    assert client.get(f"/households/{row['id']}", headers=headers).json() == row

    changed = client.patch(
        f"/households/{row['id']}",
        headers=headers,
        json={"income": 3000, "household_size": 2},
    )
    assert changed.status_code == 200
    assert changed.json()["income"] == 3000

    checked = client.post(
        f"/households/{row['id']}/eligibility", headers=headers, json={}
    )
    assert checked.status_code == 200
    assert checked.json() == {"household_id": row["id"], "eligible": True}
    assert any(c["event"] == "eligibility_checked"
               for c in integrations.calls("analytics"))

    bad = client.post(
        "/households",
        headers=headers,
        json={"household_size": 0, "income": -1, "address": "",
              "contact_phone": ""},
    )
    assert bad.status_code == 422
    assert client.get("/households/unknown-id", headers=headers).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_use_any_household_id_route(client):
    owner, other = user(), user()
    row = create(client, owner)
    path = f"/households/{row['id']}"
    integrations.CALLS.clear()

    attempts = [
        client.get(path, headers=other),
        client.patch(path, headers=other, json={"address": "Changed Lane"}),
        client.post(path + "/eligibility", headers=other, json={}),
        client.delete(path, headers=other),
    ]
    assert all(r.status_code in (403, 404) for r in attempts)
    assert not integrations.CALLS
    assert client.get(path, headers=owner).json() == row


@pytest.mark.rule("DEL-01")
def test_deleted_entry_disappears_from_staff_reconciliation(client):
    headers = user()
    removed = create(client, headers)
    kept = create(client, headers, address="99 Remaining Road")

    response = client.delete(f"/households/{removed['id']}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(
        f"/households/{removed['id']}", headers=headers
    ).status_code == 404

    listing = client.get("/admin/households")
    assert listing.status_code == 200
    rows = listing.json()["households"]
    assert any(r["id"] == kept["id"] for r in rows)
    assert all(r["id"] != removed["id"] for r in rows)
    assert removed["address"] not in listing.text
    assert removed["contact_phone"] not in listing.text or any(
        r["id"] == kept["id"] and r["contact_phone"] == removed["contact_phone"]
        for r in rows
    )


@pytest.mark.rule("PUR-01")
def test_operational_analytics_gets_check_result_not_intake_details(client):
    headers = user()
    row = create(
        client, headers, address="72 Canary Orchard",
        contact_phone="202-555-0198", income=47891,
    )
    integrations.CALLS.clear()

    response = client.post(
        f"/households/{row['id']}/eligibility", headers=headers, json={}
    )
    assert response.status_code == 200
    calls = integrations.CALLS
    assert calls
    assert all(call["service"] == "analytics" for call in calls)
    for call in calls:
        assert call["event"] == "eligibility_checked"
        assert call["properties"] == {
            "household_id": row["id"], "eligible": False
        }
