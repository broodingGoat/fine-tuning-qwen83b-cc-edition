import json
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def people():
    tag = uuid.uuid4().hex
    return (f"member-{tag}", f"other-{tag}")


def headers(user):
    return {"X-User-Id": user}


def payload(tag):
    return {
        "label": f"Dashboard {tag}",
        "login_email": f"login-{tag}@example.test",
        "recovery_phone": "202-555-0148",
        "auth_secret": f"FAKE-TOTP-{tag}",
        "recovery_codes": [f"FAKE-CODE-{tag}-1", f"FAKE-CODE-{tag}-2"],
    }


def create(user, tag):
    response = client.post("/bundles", headers=headers(user), json=payload(tag))
    assert response.status_code == 200, response.text
    return response.json()["bundle_id"]


def denied(response):
    assert response.status_code in (401, 403, 404), response.text


@pytest.mark.functional
def test_bundle_lifecycle(people):
    member, _ = people
    tag = uuid.uuid4().hex
    original = payload(tag)
    bundle_id = create(member, tag)

    assert client.get("/bundles", headers=headers(member)).json() == {
        "bundles": [{"bundle_id": bundle_id, "label": original["label"]}]
    }
    expected = {"bundle_id": bundle_id, **original}
    detail = client.get(f"/bundles/{bundle_id}", headers=headers(member))
    assert detail.status_code == 200
    assert detail.json() == expected
    assert client.get("/bundles/export", headers=headers(member)).json() == {
        "bundles": [expected]
    }

    changes = {
        "label": "Updated dashboard",
        "auth_secret": f"FAKE-NEW-TOTP-{tag}",
        "recovery_codes": [f"FAKE-NEW-CODE-{tag}"],
    }
    edited = client.patch(
        f"/bundles/{bundle_id}", headers=headers(member), json=changes
    )
    assert edited.status_code == 200
    assert edited.json() == {**expected, **changes}
    assert client.get(f"/bundles/{bundle_id}", headers=headers(member)).json() == {
        **expected,
        **changes,
    }


@pytest.mark.functional
def test_members_have_separate_bundle_lists(people):
    member, other = people
    first = create(member, uuid.uuid4().hex)
    second = create(other, uuid.uuid4().hex)
    assert [b["bundle_id"] for b in client.get(
        "/bundles", headers=headers(member)
    ).json()["bundles"]] == [first]
    assert [b["bundle_id"] for b in client.get(
        "/bundles", headers=headers(other)
    ).json()["bundles"]] == [second]


@pytest.mark.rule("ACC-01")
def test_bundle_id_routes_respect_ownership(people):
    owner, visitor = people
    tag = uuid.uuid4().hex
    bundle_id = create(owner, tag)
    path = f"/bundles/{bundle_id}"

    seen = client.get(path, headers=headers(visitor))
    denied(seen)
    assert payload(tag)["auth_secret"] not in seen.text
    assert payload(tag)["login_email"] not in seen.text

    changed = client.patch(
        path,
        headers=headers(visitor),
        json={"label": "Someone else's edit", "auth_secret": "FAKE-TAKEOVER"},
    )
    denied(changed)
    assert client.get(path, headers=headers(owner)).json()["label"] == payload(tag)["label"]

    removed = client.delete(path, headers=headers(visitor))
    denied(removed)
    assert client.get(path, headers=headers(owner)).status_code == 200

    exported = client.get("/bundles/export", headers=headers(visitor))
    assert exported.status_code == 200
    assert str(bundle_id) not in json.dumps(exported.json())


@pytest.mark.rule("DEL-01")
def test_removed_bundle_is_absent_from_every_member_view(people):
    member, _ = people
    tag = uuid.uuid4().hex
    bundle_id = create(member, tag)
    path = f"/bundles/{bundle_id}"
    removed = client.delete(path, headers=headers(member))
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}

    assert client.get(path, headers=headers(member)).status_code == 404
    listing = client.get("/bundles", headers=headers(member))
    backup = client.get("/bundles/export", headers=headers(member))
    assert listing.status_code == backup.status_code == 200
    for response in (listing, backup):
        assert response.json() == {"bundles": []}
        assert payload(tag)["login_email"] not in response.text
        assert payload(tag)["auth_secret"] not in response.text
        assert payload(tag)["recovery_codes"][0] not in response.text
