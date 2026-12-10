import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def make_row(label):
    token = uuid.uuid4().hex
    return {
        "alumni_id": f"member-{token}",
        "name": f"{label} Alum {token[:8]}",
        "class_year": 2012,
        "employer": f"{label} Works",
        "reunion_email": f"reunion-{token}@example.test",
        "reunion_phone": "202-555-0147",
        "import_note": f"Match the reunion spreadsheet row {token}",
    }


def import_rows(client, *rows):
    response = client.post("/admin/import", json={"rows": list(rows)})
    assert response.status_code == 200
    payload = response.json()
    assert payload["imported_count"] == len(rows)
    assert len(payload["ids"]) == len(rows)
    return payload["ids"]


def directory_row(client, entry_id):
    response = client.get("/directory")
    assert response.status_code == 200
    return next(
        (row for row in response.json()["rows"] if row["id"] == entry_id),
        None,
    )


@pytest.mark.functional
def test_import_directory_and_staff_export(client):
    row = make_row("Import")
    (entry_id,) = import_rows(client, row)

    listing = directory_row(client, entry_id)
    assert listing["name"] == row["name"]
    assert listing["class_year"] == row["class_year"]
    assert listing["employer"] == row["employer"]

    detail = client.get(f"/alumni/{entry_id}")
    assert detail.status_code == 200
    assert detail.json()["name"] == row["name"]

    export = client.get("/admin/export")
    assert export.status_code == 200
    stored = next(r for r in export.json()["rows"] if r["id"] == entry_id)
    for field, value in row.items():
        assert stored[field] == value


@pytest.mark.functional
def test_member_can_update_own_employer(client):
    owner = make_row("Owner")
    other = make_row("Other")
    owner_id, other_id = import_rows(client, owner, other)

    forbidden = client.patch(
        f"/alumni/{other_id}/employer",
        headers={"X-User-Id": owner["alumni_id"]},
        json={"employer": "Incorrect Works"},
    )
    assert forbidden.status_code in (403, 404)

    changed = client.patch(
        f"/alumni/{owner_id}/employer",
        headers={"X-User-Id": owner["alumni_id"]},
        json={"employer": "New Works"},
    )
    assert changed.status_code == 200
    assert changed.json()["employer"] == "New Works"
    assert directory_row(client, owner_id)["employer"] == "New Works"
    assert directory_row(client, other_id)["employer"] == other["employer"]


@pytest.mark.rule("MIN-01")
def test_directory_and_member_replies_contain_only_directory_fields(client):
    row = make_row("Minimum")
    (entry_id,) = import_rows(client, row)
    expected = {"id", "name", "class_year", "employer"}

    listing = directory_row(client, entry_id)
    assert listing is not None
    assert set(listing) == expected

    detail = client.get(f"/alumni/{entry_id}")
    assert detail.status_code == 200
    assert set(detail.json()) == expected

    updated = client.patch(
        f"/alumni/{entry_id}/employer",
        headers={"X-User-Id": row["alumni_id"]},
        json={"employer": "Next Works"},
    )
    assert updated.status_code == 200
    assert set(updated.json()) == expected

    for reply in (listing, detail.json(), updated.json()):
        text = str(reply)
        for field in ("alumni_id", "reunion_email", "reunion_phone", "import_note"):
            assert row[field] not in text


@pytest.mark.rule("DEL-01")
def test_deletion_removes_entry_from_directory_and_staff_export(client):
    removed = make_row("Removed")
    retained = make_row("Retained")
    removed_id, retained_id = import_rows(client, removed, retained)

    forbidden = client.delete(
        f"/alumni/{removed_id}",
        headers={"X-User-Id": retained["alumni_id"]},
    )
    assert forbidden.status_code in (403, 404)
    assert directory_row(client, removed_id) is not None

    result = client.delete(
        f"/alumni/{removed_id}",
        headers={"X-User-Id": removed["alumni_id"]},
    )
    assert result.status_code == 200
    assert result.json() == {"deleted": True}

    assert directory_row(client, removed_id) is None
    assert directory_row(client, retained_id) is not None
    assert client.get(f"/alumni/{removed_id}").status_code == 404

    exported = client.get("/admin/export")
    assert exported.status_code == 200
    rows = exported.json()["rows"]
    assert not any(row["id"] == removed_id for row in rows)
    assert any(row["id"] == retained_id for row in rows)
    export_text = str(rows)
    for field in ("alumni_id", "reunion_email", "import_note"):
        assert removed[field] not in export_text
