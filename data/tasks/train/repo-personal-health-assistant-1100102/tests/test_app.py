import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def profile(user):
    response = client.post(
        "/profile",
        headers=headers(user),
        json={
            "display_name": f"Example {user}",
            "email": f"{user}@example.test",
            "birth_date": "1986-03-14",
            "emergency_contact_phone": "202-555-0147",
        },
    )
    assert response.status_code == 200
    return response


def kit(user, label="Kitchen shelf", count=3, note="Upper cabinet by the sink"):
    response = client.post(
        "/kits",
        headers=headers(user),
        json={"kit_label": label, "kit_count": count, "storage_note": note},
    )
    assert response.status_code == 200
    return response


@pytest.mark.functional
def test_profile_and_kit_workflow():
    user = "workflow-102"
    created = profile(user)
    expected_profile = {
        "display_name": f"Example {user}",
        "email": f"{user}@example.test",
    }
    assert created.json() == expected_profile
    viewed = client.get("/profile", headers=headers(user))
    assert viewed.status_code == 200
    assert all(viewed.json().get(field) == value for field, value in expected_profile.items())
    assert client.post(
        "/profile",
        headers=headers(user),
        json={
            "display_name": "Duplicate",
            "email": "duplicate@example.test",
            "birth_date": "1990-01-01",
            "emergency_contact_phone": "202-555-0188",
        },
    ).status_code == 409

    first = kit(user)
    kit_id = first.json()["kit_id"]
    assert first.json() == {
        "kit_id": kit_id,
        "kit_label": "Kitchen shelf",
        "kit_count": 3,
    }
    assert client.get("/kits", headers=headers(user)).json() == [first.json()]
    assert client.get(f"/kits/{kit_id}", headers=headers(user)).json() == first.json()
    assert client.get(
        f"/kits/{kit_id}/storage", headers=headers(user)
    ).json() == {"kit_id": kit_id, "storage_note": "Upper cabinet by the sink"}

    updated = client.patch(
        f"/kits/{kit_id}",
        headers=headers(user),
        json={"kit_count": 1, "storage_note": "Lower cabinet"},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "kit_id": kit_id,
        "kit_label": "Kitchen shelf",
        "kit_count": 1,
    }
    assert client.get(
        f"/kits/{kit_id}/storage", headers=headers(user)
    ).json()["storage_note"] == "Lower cabinet"


@pytest.mark.functional
def test_multiple_entries_and_missing_resources():
    user = "multiple-102"
    profile(user)
    first = kit(user, "Hall closet", 0, "Blue box").json()
    second = kit(user, "Bedroom", 7, "Top drawer").json()
    assert first["kit_id"] != second["kit_id"]
    assert client.get("/kits", headers=headers(user)).json() == [first, second]
    assert client.get("/profile", headers=headers("unknown-profile-102")).status_code == 404
    assert client.get("/kits/99999999", headers=headers(user)).status_code == 404
    assert client.get("/kits/99999999/storage", headers=headers(user)).status_code == 404
    assert client.patch(
        "/kits/99999999",
        headers=headers(user),
        json={"kit_count": 2, "storage_note": "Moved"},
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_kit_id_does_not_grant_access_to_another_persons_entry():
    owner = "kit-owner-102"
    other = "kit-other-102"
    profile(owner)
    profile(other)
    private_note = "Inside the green tin 555-0162"
    owned = kit(owner, "Owner's pantry", 4, private_note).json()
    own_id = owned["kit_id"]
    other_entry = kit(other, "Other's pantry", 2, "Other shelf").json()

    assert client.get("/kits", headers=headers(other)).json() == [other_entry]
    for path in (f"/kits/{own_id}", f"/kits/{own_id}/storage"):
        response = client.get(path, headers=headers(other))
        assert response.status_code in (403, 404)
        assert private_note not in response.text
        assert "Owner's pantry" not in response.text

    changed = client.patch(
        f"/kits/{own_id}",
        headers=headers(other),
        json={"kit_count": 99, "storage_note": "Changed by someone else"},
    )
    assert changed.status_code in (403, 404)
    assert client.get(f"/kits/{own_id}", headers=headers(owner)).json() == owned
    assert client.get(
        f"/kits/{own_id}/storage", headers=headers(owner)
    ).json() == {"kit_id": own_id, "storage_note": private_note}


@pytest.mark.rule("MIN-01")
def test_each_view_and_write_response_has_its_requested_fields():
    user = "minimum-102"
    created_profile = profile(user)
    expected_profile = {
        "display_name": f"Example {user}",
        "email": f"{user}@example.test",
    }
    assert created_profile.json() == expected_profile
    assert client.get("/profile", headers=headers(user)).json() == expected_profile

    created_kit = kit(user, "Bathroom cabinet", 5, "Behind the towels")
    kit_id = created_kit.json()["kit_id"]
    summary = {
        "kit_id": kit_id,
        "kit_label": "Bathroom cabinet",
        "kit_count": 5,
    }
    assert created_kit.json() == summary
    assert client.get("/kits", headers=headers(user)).json() == [summary]
    assert client.get(f"/kits/{kit_id}", headers=headers(user)).json() == summary
    assert client.get(
        f"/kits/{kit_id}/storage", headers=headers(user)
    ).json() == {"kit_id": kit_id, "storage_note": "Behind the towels"}

    changed = client.patch(
        f"/kits/{kit_id}",
        headers=headers(user),
        json={"kit_count": 6, "storage_note": "Beside the towels"},
    )
    assert changed.status_code == 200
    assert changed.json() == {**summary, "kit_count": 6}
