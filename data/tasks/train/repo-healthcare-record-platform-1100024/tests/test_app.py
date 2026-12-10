import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)

ALICE = {"X-User-Id": "staff-a"}
BOB = {"X-User-Id": "staff-b"}


@pytest.fixture(autouse=True)
def bootstrap():
    integrations.CALLS.clear()
    response = client.post(
        "/admin/bootstrap",
        json={
            "accounts": [
                {
                    "user_id": "staff-a",
                    "email": "alice@example.test",
                    "display_name": "Alice Example",
                    "organization_ids": ["clinic-east"],
                },
                {
                    "user_id": "staff-b",
                    "email": "bob@example.test",
                    "display_name": "Bob Example",
                    "organization_ids": ["clinic-west"],
                },
            ]
        },
    )
    assert response.status_code == 200
    assert response.json() == {"count": 2}


def create(headers=ALICE, **overrides):
    payload = {
        "organization_id": "clinic-east",
        "new_email": "alice.next@example.test",
        "reason": "Changing my work address",
    }
    payload.update(overrides)
    return client.post("/me/email-changes", headers=headers, json=payload)


@pytest.mark.functional
def test_create_list_read_and_update():
    created = create()
    assert created.status_code == 200
    assert created.json() == {"change_id": 1, "status": "pending"}

    expected = {
        "change_id": 1,
        "organization_id": "clinic-east",
        "new_email": "alice.next@example.test",
        "reason": "Changing my work address",
        "status": "pending",
    }
    assert client.get("/me/email-changes", headers=ALICE).json() == {
        "changes": [expected]
    }
    assert client.get("/email-changes/1", headers=ALICE).json() == expected

    updated = client.patch(
        "/email-changes/1",
        headers=ALICE,
        json={"reason": "My clinic mailbox changed"},
    )
    assert updated.status_code == 200
    expected["reason"] = "My clinic mailbox changed"
    assert updated.json() == expected
    assert client.get("/email-changes/1", headers=ALICE).json() == expected


@pytest.mark.functional
def test_membership_and_address_checks():
    assert create(organization_id="clinic-west").status_code in (400, 403)
    assert create(new_email="not-an-address").status_code in (400, 422)
    assert create(new_email="bob@example.test").status_code in (400, 409)
    assert client.get("/me/email-changes", headers=ALICE).json() == {
        "changes": []
    }
    assert client.get("/me/email-changes").status_code in (401, 403)


@pytest.mark.rule("ACC-01")
def test_change_ids_cannot_be_used_to_read_or_edit_another_staff_members_request():
    assert create().status_code == 200

    read = client.get("/email-changes/1", headers=BOB)
    assert read.status_code in (403, 404)
    assert "alice.next@example.test" not in read.text
    assert "Changing my work address" not in read.text

    edit = client.patch(
        "/email-changes/1",
        headers=BOB,
        json={"reason": "Changed by another member"},
    )
    assert edit.status_code in (403, 404)
    assert client.get("/email-changes/1", headers=ALICE).json()["reason"] == (
        "Changing my work address"
    )
    assert client.get("/me/email-changes", headers=BOB).json() == {
        "changes": []
    }


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_addresses_people_or_invalid_input():
    duplicate = create(new_email="bob@example.test")
    assert duplicate.status_code in (400, 409)
    for value in ("bob@example.test", "Bob Example", "staff-b"):
        assert value not in duplicate.text

    malformed = client.post(
        "/me/email-changes",
        headers=ALICE,
        json={
            "organization_id": "clinic-east",
            "new_email": "alice.next@example.test",
            "reason": {"notes": "distinctive-invalid-input-555-0198"},
        },
    )
    assert malformed.status_code in (400, 422)
    assert "distinctive-invalid-input-555-0198" not in malformed.text

    missing = client.get("/email-changes/987654", headers=ALICE)
    assert missing.status_code == 404
    assert "alice@example.test" not in missing.text
