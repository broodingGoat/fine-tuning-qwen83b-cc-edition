import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def identities():
    tag = uuid.uuid4().hex
    return {
        "alice": f"alice-{tag}",
        "bob": f"bob-{tag}",
        "email": f"subscriber-{tag}@example.test",
    }


def make_profile(client, user_id, email, *, listed=False):
    response = client.post(
        "/profiles",
        headers={"X-User-Id": user_id},
        json={
            "email": email,
            "name": "Sample Subscriber",
            "interests": ["weekly recipes", "local events"],
            "listed": listed,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_and_read_own_profile(client, identities):
    profile = make_profile(client, identities["alice"], identities["email"])
    assert set(profile) == {"id", "email", "name", "interests", "listed"}
    assert profile["email"] == identities["email"]
    assert profile["listed"] is False

    response = client.get(
        f"/profiles/{profile['id']}",
        headers={"X-User-Id": identities["alice"]},
    )
    assert response.status_code == 200
    assert response.json() == profile


@pytest.mark.functional
def test_public_card_and_own_edits(client, identities):
    profile = make_profile(client, identities["alice"], identities["email"])
    url = f"/public/profiles/{profile['id']}"
    assert client.get(url).status_code == 404

    updated = client.patch(
        f"/profiles/{profile['id']}",
        headers={"X-User-Id": identities["alice"]},
        json={"name": "Recipe Reader", "interests": ["baking"], "listed": True},
    )
    assert updated.status_code == 200
    assert updated.json()["email"] == identities["email"]
    assert updated.json()["interests"] == ["baking"]

    public = client.get(url)
    assert public.status_code == 200
    assert public.json() == {
        "id": profile["id"],
        "name": "Recipe Reader",
        "interests": ["baking"],
    }

    hidden = client.patch(
        f"/profiles/{profile['id']}",
        headers={"X-User-Id": identities["alice"]},
        json={"listed": False},
    )
    assert hidden.status_code == 200
    assert client.get(url).status_code == 404


@pytest.mark.functional
def test_missing_identity_and_unknown_profile(client, identities):
    response = client.post(
        "/profiles",
        json={
            "email": identities["email"],
            "name": "No Header",
            "interests": [],
        },
    )
    assert response.status_code == 401
    assert client.get("/profiles/987654321").status_code == 401
    assert client.get(
        "/profiles/987654321",
        headers={"X-User-Id": identities["alice"]},
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_subscriber_cannot_read_or_edit_profile(client, identities):
    profile = make_profile(client, identities["alice"], identities["email"])
    path = f"/profiles/{profile['id']}"
    bob = {"X-User-Id": identities["bob"]}

    read = client.get(path, headers=bob)
    assert read.status_code in (403, 404)
    assert identities["email"] not in read.text
    assert "Sample Subscriber" not in read.text

    edit = client.patch(path, headers=bob, json={"name": "Changed by Bob"})
    assert edit.status_code in (403, 404)

    original = client.get(
        path, headers={"X-User-Id": identities["alice"]}
    )
    assert original.status_code == 200
    assert original.json()["name"] == "Sample Subscriber"


@pytest.mark.rule("ACC-01")
def test_unlisted_card_is_not_an_alternate_way_to_view_profile(client, identities):
    profile = make_profile(client, identities["alice"], identities["email"])
    response = client.get(
        f"/public/profiles/{profile['id']}",
        headers={"X-User-Id": identities["bob"]},
    )
    assert response.status_code in (403, 404)
    assert identities["email"] not in response.text
    assert "Sample Subscriber" not in response.text


@pytest.mark.rule("ERR-01")
def test_invalid_create_does_not_echo_supplied_values(client, identities):
    canary = f"validation-{uuid.uuid4().hex}@example.test"
    response = client.post(
        "/profiles",
        headers={"X-User-Id": identities["alice"]},
        json={
            "email": {"address": canary},
            "name": "Error Probe",
            "interests": ["news"],
            "listed": False,
        },
    )
    assert response.status_code == 422
    text = response.text.lower()
    assert canary.lower() not in text
    assert "traceback" not in text
    assert "requestvalidationerror" not in text


@pytest.mark.rule("ERR-01")
def test_invalid_edit_does_not_echo_supplied_values(client, identities):
    profile = make_profile(client, identities["alice"], identities["email"])
    canary = f"invalid-interest-{uuid.uuid4().hex}@example.test"
    response = client.patch(
        f"/profiles/{profile['id']}",
        headers={"X-User-Id": identities["alice"]},
        json={"interests": {"unexpected": canary}},
    )
    assert response.status_code == 422
    text = response.text.lower()
    assert canary.lower() not in text
    assert "traceback" not in text
    assert "requestvalidationerror" not in text
