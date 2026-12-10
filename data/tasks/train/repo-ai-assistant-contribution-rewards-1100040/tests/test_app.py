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
    return {"X-User-Id": "contributor-" + uuid.uuid4().hex}


def entry(client, headers, **changes):
    data = {
        "project": "River cleanup",
        "points": 12,
        "city": "Fictionville",
        "contact_email": "river.coordinator@example.test",
        "emergency_contact_phone": "202-555-0148",
        "contribution_note": "Meet at the blue gate at nine",
    }
    data.update(changes)
    response = client.post("/entries", headers=headers, json=data)
    assert response.status_code in (200, 201)
    return response.json()


@pytest.mark.functional
def test_contribution_views_and_balance(client):
    headers = user()
    first = entry(client, headers)
    second = entry(client, headers, project="Food drive", points=8)

    listed = client.get("/entries", headers=headers)
    assert listed.status_code == 200
    ids = {item["id"] for item in listed.json()["entries"]}
    assert {first["id"], second["id"]}.issubset(ids)

    detail = client.get(f"/entries/{first['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["city"] == "Fictionville"

    summary = client.get(f"/entries/{first['id']}/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["points"] == 12

    balance = client.get("/balances", headers=headers)
    assert balance.status_code == 200
    assert balance.json() == {"points": 20}


@pytest.mark.functional
def test_edit_and_notice_preference(client):
    headers = user()
    created = entry(client, headers)

    changed = client.patch(
        f"/entries/{created['id']}",
        headers=headers,
        json={"project": "Park planting", "city": "Sampletown"},
    )
    assert changed.status_code == 200
    assert changed.json()["project"] == "Park planting"
    assert changed.json()["city"] == "Sampletown"
    assert changed.json()["points"] == 12

    assert client.get("/preferences", headers=headers).json() == {
        "email_notices": False
    }
    saved = client.put(
        "/preferences", headers=headers, json={"email_notices": True}
    )
    assert saved.status_code == 200
    assert saved.json() == {"email_notices": True}
    assert client.get("/preferences", headers=headers).json() == {
        "email_notices": True
    }


@pytest.mark.rule("ACC-01")
def test_other_contributors_entry_is_unavailable_through_every_id_route(client):
    owner, other = user(), user()
    created = entry(client, owner)
    entry_id = created["id"]

    for path in (f"/entries/{entry_id}", f"/entries/{entry_id}/summary"):
        response = client.get(path, headers=other)
        assert response.status_code in (403, 404)
        assert "River cleanup" not in response.text
        assert "Fictionville" not in response.text

    edited = client.patch(
        f"/entries/{entry_id}",
        headers=other,
        json={"project": "Changed by another contributor", "city": "Elsewhere"},
    )
    assert edited.status_code in (403, 404)

    original = client.get(f"/entries/{entry_id}", headers=owner)
    assert original.status_code == 200
    assert original.json()["project"] == "River cleanup"
    assert original.json()["city"] == "Fictionville"

    other_list = client.get("/entries", headers=other)
    assert other_list.status_code == 200
    assert entry_id not in [item["id"] for item in other_list.json()["entries"]]
    assert client.get("/balances", headers=other).json() == {"points": 0}


@pytest.mark.rule("MIN-01")
def test_each_view_returns_its_screen_fields_only(client):
    headers = user()
    created = entry(client, headers)
    entry_id = created["id"]
    compact = {"id": entry_id, "project": "River cleanup", "points": 12}
    detailed = {**compact, "city": "Fictionville"}

    assert created == compact
    assert client.get(f"/entries/{entry_id}", headers=headers).json() == detailed
    assert client.get(
        f"/entries/{entry_id}/summary", headers=headers
    ).json() == compact

    listed = client.get("/entries", headers=headers).json()
    assert set(listed) == {"entries"}
    assert listed["entries"] == [compact]

    edited = client.patch(
        f"/entries/{entry_id}", headers=headers, json={"city": "Sampletown"}
    )
    assert edited.status_code == 200
    assert edited.json() == {**compact, "city": "Sampletown"}
