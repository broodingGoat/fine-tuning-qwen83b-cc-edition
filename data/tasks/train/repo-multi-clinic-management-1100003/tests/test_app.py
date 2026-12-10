import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def board():
    client = TestClient(app)
    tag = uuid.uuid4().hex[:12]
    alice = f"staff-a-{tag}"
    bob = f"staff-b-{tag}"
    a_id = f"assignment-a-{tag}"
    b_id = f"assignment-b-{tag}"

    for staff_id, name, email, phone in (
        (alice, "Ada North", f"ada-{tag}@example.test", "202-555-0101"),
        (bob, "Ben South", f"ben-{tag}@example.test", "202-555-0199"),
    ):
        response = client.post(
            "/admin/staff",
            json={
                "staff_id": staff_id,
                "name": name,
                "work_email": email,
                "work_phone": phone,
            },
        )
        assert response.status_code == 200

    for assignment_id, staff_id, clinic, note, extension in (
        (a_id, alice, "Harbor Clinic", "Cover reception", "4101"),
        (b_id, bob, "Hill Clinic", "Open the front desk", "4999"),
    ):
        response = client.post(
            "/admin/assignments",
            json={
                "assignment_id": assignment_id,
                "staff_id": staff_id,
                "clinic_name": clinic,
                "role": "Reception coordinator",
                "shift_note": note,
                "desk_extension": extension,
            },
        )
        assert response.status_code == 200

    return client, alice, bob, a_id, b_id


def as_user(staff_id):
    return {"X-User-Id": staff_id}


@pytest.mark.functional
def test_staff_profile_and_assignment_board(board):
    client, alice, _, a_id, _ = board

    profile = client.get("/staff/me", headers=as_user(alice))
    assert profile.status_code == 200
    assert profile.json()["name"] == "Ada North"
    assert profile.json()["work_email"].endswith("@example.test")

    listing = client.get("/assignments", headers=as_user(alice))
    assert listing.status_code == 200
    assert any(row["assignment_id"] == a_id for row in listing.json()["assignments"])

    detail = client.get(f"/assignments/{a_id}", headers=as_user(alice))
    assert detail.status_code == 200
    assert detail.json()["shift_note"] == "Cover reception"


@pytest.mark.functional
def test_edit_and_delete_an_assignment(board):
    client, alice, _, a_id, _ = board
    changed = client.patch(
        f"/assignments/{a_id}/note",
        headers=as_user(alice),
        json={"shift_note": "Hand over keys at noon"},
    )
    assert changed.status_code == 200
    assert changed.json()["shift_note"] == "Hand over keys at noon"
    assert (
        client.get(f"/assignments/{a_id}", headers=as_user(alice))
        .json()["shift_note"]
        == "Hand over keys at noon"
    )

    removed = client.delete(f"/assignments/{a_id}", headers=as_user(alice))
    assert removed.status_code == 200
    assert removed.json()["deleted"] is True
    assert client.get(f"/assignments/{a_id}", headers=as_user(alice)).status_code == 404


@pytest.mark.functional
def test_unknown_staff_and_duplicate_ids(board):
    client, alice, _, a_id, _ = board
    assert client.get("/staff/me", headers=as_user("unknown-staff")).status_code == 404
    assert client.get("/staff/me").status_code in (401, 422)
    assert client.post(
        "/admin/staff",
        json={
            "staff_id": alice,
            "name": "Another Name",
            "work_email": "other@example.test",
            "work_phone": "202-555-0188",
        },
    ).status_code == 409
    assert client.post(
        "/admin/assignments",
        json={
            "assignment_id": a_id,
            "staff_id": alice,
            "clinic_name": "Another Clinic",
            "role": "Coordinator",
            "shift_note": "Another note",
            "desk_extension": "4000",
        },
    ).status_code == 409


@pytest.mark.rule("ACC-01")
def test_assignment_ids_cannot_cross_staff_boundaries(board):
    client, alice, bob, a_id, b_id = board

    alice_list = client.get("/assignments", headers=as_user(alice))
    assert alice_list.status_code == 200
    assert {x["assignment_id"] for x in alice_list.json()["assignments"]} == {a_id}

    assert client.get(f"/assignments/{b_id}", headers=as_user(alice)).status_code in (
        403,
        404,
    )
    assert client.patch(
        f"/assignments/{b_id}/note",
        headers=as_user(alice),
        json={"shift_note": "Unauthorized edit"},
    ).status_code in (403, 404)
    assert client.delete(
        f"/assignments/{b_id}", headers=as_user(alice)
    ).status_code in (403, 404)

    own = client.get(f"/assignments/{b_id}", headers=as_user(bob))
    assert own.status_code == 200
    assert own.json()["shift_note"] == "Open the front desk"


@pytest.mark.rule("MIN-01")
def test_each_staff_screen_gets_its_specified_fields(board):
    client, alice, _, a_id, _ = board

    profile = client.get("/staff/me", headers=as_user(alice))
    assert profile.status_code == 200
    assert set(profile.json()) == {
        "staff_id",
        "name",
        "work_email",
        "work_phone",
    }

    listing = client.get("/assignments", headers=as_user(alice))
    assert listing.status_code == 200
    assert set(listing.json()) == {"assignments"}
    assert len(listing.json()["assignments"]) == 1
    assert set(listing.json()["assignments"][0]) == {
        "assignment_id",
        "clinic_name",
        "role",
    }

    detail = client.get(f"/assignments/{a_id}", headers=as_user(alice))
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "assignment_id",
        "clinic_name",
        "role",
        "shift_note",
    }
    assert "4101" not in detail.text

    updated = client.patch(
        f"/assignments/{a_id}/note",
        headers=as_user(alice),
        json={"shift_note": "New handover note"},
    )
    assert updated.status_code == 200
    assert set(updated.json()) == {"assignment_id", "shift_note"}
