import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def accounts():
    tag = uuid.uuid4().hex
    people = []
    for n in (1, 2):
        person = {
            "user_id": f"user-{n}-{tag}",
            "account_holder_id": f"FAKE-HOLDER-{n}-{tag}",
            "contact_email": f"holder{n}-{tag}@example.test",
            "contact_phone": f"202-555-01{n:02d}",
            "birth_date": f"199{n}-02-03",
            "internal_note": f"Fake account setup note {n} {tag}",
        }
        response = client.post("/admin/accounts", json=person)
        assert response.status_code == 200, response.text
        people.append(person)
    return people


def headers(person):
    return {"X-User-Id": person["user_id"]}


def create_transaction(person, count=3, note="Fake review note"):
    response = client.post(
        "/transactions",
        headers=headers(person),
        json={
            "account_holder_id": person["account_holder_id"],
            "occurred_at": "2026-06-12T10:15:00Z",
            "transaction_count": count,
            "review_note": note,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_transaction_workflow(accounts):
    owner = accounts[0]
    first = create_transaction(owner, 3)
    second = create_transaction(owner, 4)
    assert first["id"] != second["id"]
    assert client.get(
        f"/transactions/{first['id']}", headers=headers(owner)
    ).json()["review_note"] == "Fake review note"

    updated = client.patch(
        f"/transactions/{first['id']}",
        headers=headers(owner),
        json={"transaction_count": 5, "review_note": "Reviewed twice"},
    )
    assert updated.status_code == 200
    assert updated.json()["transaction_count"] == 5
    assert updated.json()["review_note"] == "Reviewed twice"

    listing = client.get("/transactions", headers=headers(owner))
    assert listing.status_code == 200
    assert listing.json()["total_count"] == 9
    assert {row["id"] for row in listing.json()["transactions"]} == {
        first["id"],
        second["id"],
    }

    activity = client.get(
        f"/accounts/{owner['account_holder_id']}/activity",
        headers=headers(owner),
    )
    assert activity.status_code == 200
    assert activity.json()["transaction_total"] == 9
    assert activity.json()["latest_at"] == "2026-06-12T10:15:00Z"


@pytest.mark.rule("ACC-01")
def test_transaction_ids_cannot_be_read_or_changed_by_another_user(accounts):
    owner, other = accounts
    record = create_transaction(owner, note="Owner's distinctive fake review note")
    path = f"/transactions/{record['id']}"

    read = client.get(path, headers=headers(other))
    assert read.status_code in (403, 404)
    assert "Owner's distinctive fake review note" not in read.text

    change = client.patch(
        path,
        headers=headers(other),
        json={"transaction_count": 99, "review_note": "Intruder edit"},
    )
    assert change.status_code in (403, 404)
    unchanged = client.get(path, headers=headers(owner))
    assert unchanged.status_code == 200
    assert unchanged.json()["transaction_count"] == 3
    assert unchanged.json()["review_note"] == "Owner's distinctive fake review note"


@pytest.mark.rule("ACC-01")
def test_account_id_and_list_are_scoped_to_caller(accounts):
    owner, other = accounts
    record = create_transaction(owner, count=7)
    create_transaction(other, count=2)

    foreign_activity = client.get(
        f"/accounts/{owner['account_holder_id']}/activity",
        headers=headers(other),
    )
    assert foreign_activity.status_code in (403, 404)

    other_list = client.get("/transactions", headers=headers(other))
    assert other_list.status_code == 200
    assert other_list.json()["total_count"] == 2
    assert record["id"] not in {
        row["id"] for row in other_list.json()["transactions"]
    }

    foreign_creation = client.post(
        "/transactions",
        headers=headers(other),
        json={
            "account_holder_id": owner["account_holder_id"],
            "occurred_at": "2026-07-01T12:00:00Z",
            "transaction_count": 40,
            "review_note": "Foreign account",
        },
    )
    assert foreign_creation.status_code in (403, 404)


@pytest.mark.rule("MIN-01")
def test_list_and_activity_have_only_their_requested_fields(accounts):
    owner = accounts[0]
    create_transaction(owner, note="List should not contain this fake note")
    listing = client.get("/transactions", headers=headers(owner))
    assert listing.status_code == 200
    assert set(listing.json()) == {"transactions", "total_count"}
    assert len(listing.json()["transactions"]) == 1
    assert set(listing.json()["transactions"][0]) == {
        "id", "occurred_at", "transaction_count"
    }

    activity = client.get(
        f"/accounts/{owner['account_holder_id']}/activity",
        headers=headers(owner),
    )
    assert activity.status_code == 200
    assert set(activity.json()) == {
        "account_holder_id", "transaction_total", "latest_at"
    }


@pytest.mark.rule("MIN-01")
def test_account_creation_and_transaction_detail_fields(accounts):
    owner = accounts[0]
    record = create_transaction(owner)
    assert set(record) == {
        "id", "account_holder_id", "occurred_at",
        "transaction_count", "review_note"
    }
    detail = client.get(
        f"/transactions/{record['id']}", headers=headers(owner)
    )
    assert detail.status_code == 200
    assert set(detail.json()) == set(record)

    changed = client.patch(
        f"/transactions/{record['id']}",
        headers=headers(owner),
        json={"transaction_count": 8, "review_note": "Checked"},
    )
    assert changed.status_code == 200
    assert set(changed.json()) == set(record)

    tag = uuid.uuid4().hex
    created = client.post(
        "/admin/accounts",
        json={
            "user_id": f"extra-{tag}",
            "account_holder_id": f"FAKE-HOLDER-extra-{tag}",
            "contact_email": f"extra-{tag}@example.test",
            "contact_phone": "202-555-0199",
            "birth_date": "1990-01-02",
            "internal_note": "Fake internal note",
        },
    )
    assert created.status_code == 200
    assert set(created.json()) == {"user_id", "account_holder_id"}
