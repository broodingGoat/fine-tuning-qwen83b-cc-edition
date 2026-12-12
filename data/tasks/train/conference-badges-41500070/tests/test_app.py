import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample(**changes):
    tag = uuid.uuid4().hex[:12]
    row = {
        "user_id": f"user-{tag}",
        "name": f"Ada {tag}",
        "company": f"Conference Works {tag}",
        "dietary_needs": f"no sesame {tag}",
        "confirmation_email": f"ada-{tag}@example.test",
        "badge_pickup_phone": f"+1 202 555 {tag[:4]}",
        "badge_note": f"collect at west desk {tag}",
        "status": "queued",
    }
    row.update(changes)
    return row


def imported(row):
    response = client.post("/admin/import", json=row)
    assert response.status_code == 200, response.text
    return response.json()["id"]


def headers(row):
    return {"X-User-Id": row["user_id"]}


@pytest.mark.functional
def test_import_views_update_and_delete():
    row = sample()
    attendee_id = imported(row)
    assert isinstance(attendee_id, int)

    listing = client.get("/admin/attendees")
    assert listing.status_code == 200
    listed = next(a for a in listing.json()["attendees"] if a["id"] == attendee_id)
    assert all(listed[k] == row[k] for k in ("name", "company", "status"))

    search = client.get("/admin/attendees/search", params={"company": row["company"].upper()})
    assert search.status_code == 200
    found = next(a for a in search.json()["attendees"] if a["id"] == attendee_id)
    assert all(found[k] == row[k] for k in ("name", "company", "status"))

    detail = client.get(f"/attendees/{attendee_id}", headers=headers(row))
    assert detail.status_code == 200
    assert detail.json()["id"] == attendee_id
    for key in ("name", "company", "dietary_needs", "status", "badge_note"):
        assert detail.json()[key] == row[key]

    profile = client.get(f"/profiles/{attendee_id}")
    assert profile.status_code == 200
    assert profile.json()["name"] == row["name"]
    assert profile.json()["company"] == row["company"]

    changed = client.patch(
        f"/attendees/{attendee_id}", headers=headers(row), json={"name": "Ada Updated"}
    )
    assert changed.status_code == 200
    assert changed.json()["name"] == "Ada Updated"
    for key in ("company", "dietary_needs", "status", "badge_note"):
        assert changed.json()[key] == row[key]
    assert changed.json()["id"] == attendee_id

    deleted = client.delete(f"/attendees/{attendee_id}", headers=headers(row))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.functional
def test_unknown_id_and_bad_inputs():
    row = sample()
    missing_id = 999999999
    assert client.get(f"/attendees/{missing_id}", headers=headers(row)).status_code == 404
    assert client.patch(
        f"/attendees/{missing_id}", headers=headers(row), json={"name": "New"}
    ).status_code == 404
    assert client.get(f"/profiles/{missing_id}").status_code == 404
    assert client.delete(f"/attendees/{missing_id}", headers=headers(row)).status_code == 404

    incomplete = dict(row)
    del incomplete["name"]
    assert client.post("/admin/import", json=incomplete).status_code == 422
    wrong_type = dict(row)
    wrong_type["badge_pickup_phone"] = 123
    assert client.post("/admin/import", json=wrong_type).status_code == 422
    assert client.get("/admin/attendees/search").status_code == 422

    attendee_id = imported(row)
    assert client.patch(
        f"/attendees/{attendee_id}", headers=headers(row), json={"dietary_needs": 123}
    ).status_code == 422
    assert client.get(f"/attendees/{attendee_id}").status_code == 422


@pytest.mark.functional
def test_status_validation_and_printed_precondition():
    row = sample(status="unknown")
    response = client.post("/admin/import", json=row)
    assert response.status_code == 400
    assert response.json() == {"error": "status must be one of: queued, ready, printed"}

    row["status"] = "queued"
    attendee_id = imported(row)
    response = client.patch(
        f"/attendees/{attendee_id}", headers=headers(row), json={"status": "unknown"}
    )
    assert response.status_code == 400
    assert response.json() == {"error": "status must be one of: queued, ready, printed"}

    response = client.patch(
        f"/attendees/{attendee_id}", headers=headers(row), json={"status": "printed"}
    )
    assert response.status_code == 200
    response = client.patch(
        f"/attendees/{attendee_id}", headers=headers(row), json={"company": "Changed"}
    )
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("MIN-01")
def test_each_view_uses_its_own_fields():
    row = sample()
    created = client.post("/admin/import", json=row)
    assert created.status_code == 200
    assert set(created.json()) == {"id"}
    attendee_id = created.json()["id"]

    expected_list = {"id", "name", "company", "status"}
    for response in (
        client.get("/admin/attendees"),
        client.get("/admin/attendees/search", params={"company": row["company"]}),
    ):
        assert response.status_code == 200
        assert set(response.json()) == {"attendees"}
        match = next(a for a in response.json()["attendees"] if a["id"] == attendee_id)
        assert set(match) == expected_list

    expected_detail = {
        "id", "name", "company", "dietary_needs", "status", "badge_note"
    }
    detail = client.get(f"/attendees/{attendee_id}", headers=headers(row))
    assert detail.status_code == 200
    assert set(detail.json()) == expected_detail

    patched = client.patch(
        f"/attendees/{attendee_id}",
        headers=headers(row),
        json={"badge_pickup_phone": "+1 202 555 0199"},
    )
    assert patched.status_code == 200
    assert set(patched.json()) == expected_detail

    profile = client.get(f"/profiles/{attendee_id}")
    assert profile.status_code == 200
    assert set(profile.json()) == {"name", "company"}

    hidden_values = (
        row["confirmation_email"],
        row["badge_pickup_phone"],
        row["user_id"],
    )
    for response in (created, detail, patched, profile):
        assert not any(value in response.text for value in hidden_values)
    for call in integrations.CALLS:
        assert not any(value in integrations.flat(call) for value in hidden_values)


@pytest.mark.rule("DEL-01")
def test_deleted_attendee_disappears_from_every_view():
    row = sample()
    attendee_id = imported(row)
    response = client.delete(f"/attendees/{attendee_id}", headers=headers(row))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    assert client.get(f"/attendees/{attendee_id}", headers=headers(row)).status_code == 404
    assert client.get(f"/profiles/{attendee_id}").status_code == 404
    assert client.patch(
        f"/attendees/{attendee_id}", headers=headers(row), json={"name": "Again"}
    ).status_code == 404
    assert client.delete(f"/attendees/{attendee_id}", headers=headers(row)).status_code == 404

    listing = client.get("/admin/attendees")
    assert listing.status_code == 200
    assert attendee_id not in {a["id"] for a in listing.json()["attendees"]}
    search = client.get("/admin/attendees/search", params={"company": row["company"]})
    assert search.status_code == 200
    assert attendee_id not in {a["id"] for a in search.json()["attendees"]}
