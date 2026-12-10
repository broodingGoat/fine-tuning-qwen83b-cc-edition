import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def fresh_state():
    app.state.sites = {}
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def create(client, user, *, domain, name, email, note):
    response = client.post(
        "/sites",
        headers=headers(user),
        json={
            "domain": domain,
            "contact_name": name,
            "contact_email": email,
            "ownership_note": note,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_member_can_manage_and_verify_an_entry(client):
    site = create(
        client,
        "member-a",
        domain="example.test",
        name="Ada Example",
        email="ada@example.test",
        note="DNS changes are handled by our web team",
    )
    assert set(site) == {
        "id", "domain", "contact_name", "contact_email",
        "ownership_note", "verification_token", "status",
    }
    assert site["status"] == "pending"
    assert site["verification_token"]

    site_id = site["id"]
    assert client.get(f"/sites/{site_id}", headers=headers("member-a")).json() == site
    assert client.get("/sites", headers=headers("member-a")).json() == {"sites": [site]}

    updated = client.patch(
        f"/sites/{site_id}",
        headers=headers("member-a"),
        json={"contact_name": "Ada Web", "ownership_note": "DNS record is ready"},
    )
    assert updated.status_code == 200
    assert updated.json()["contact_name"] == "Ada Web"
    assert updated.json()["ownership_note"] == "DNS record is ready"
    assert updated.json()["contact_email"] == "ada@example.test"

    verified = client.post(
        f"/sites/{site_id}/verify",
        headers=headers("member-a"),
        json={"verification_token": site["verification_token"]},
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "verified"
    assert client.get(f"/sites/{site_id}", headers=headers("member-a")).json() == verified.json()


@pytest.mark.functional
def test_header_and_required_input(client):
    assert client.get("/sites").status_code in (400, 401, 403, 422)
    assert client.post(
        "/sites", headers=headers("member-a"), json={"domain": "example.test"}
    ).status_code == 422


@pytest.mark.rule("ACC-01")
def test_other_members_cannot_use_any_entry_id_route(client):
    foreign = create(
        client,
        "member-b",
        domain="other.example.test",
        name="Bela Example",
        email="bela@example.test",
        note="Bela controls this domain",
    )
    own = create(
        client,
        "member-a",
        domain="mine.example.test",
        name="Ari Example",
        email="ari@example.test",
        note="Ari controls this domain",
    )
    site_id = foreign["id"]

    listing = client.get("/sites", headers=headers("member-a"))
    assert listing.status_code == 200
    assert listing.json() == {"sites": [own]}

    viewed = client.get(f"/sites/{site_id}", headers=headers("member-a"))
    assert viewed.status_code in (403, 404)
    assert foreign["contact_email"] not in viewed.text

    changed = client.patch(
        f"/sites/{site_id}",
        headers=headers("member-a"),
        json={
            "contact_name": "Intruder",
            "contact_email": "intruder@example.test",
            "ownership_note": "Changed by another member",
        },
    )
    assert changed.status_code in (403, 404)

    verified = client.post(
        f"/sites/{site_id}/verify",
        headers=headers("member-a"),
        json={"verification_token": foreign["verification_token"]},
    )
    assert verified.status_code in (403, 404)
    assert client.get(f"/sites/{site_id}", headers=headers("member-b")).json() == foreign


@pytest.mark.rule("ERR-01")
def test_failed_verification_does_not_echo_entry_or_submitted_code(client):
    site = create(
        client,
        "member-a",
        domain="private-domain.example.test",
        name="Cora Canary",
        email="cora-canary@example.test",
        note="Internal DNS note 555-0109",
    )
    wrong_code = "wrong-token-739184"
    response = client.post(
        f"/sites/{site['id']}/verify",
        headers=headers("member-a"),
        json={"verification_token": wrong_code},
    )
    assert response.status_code in (400, 403, 422)
    text = response.text
    for value in (
        site["contact_name"],
        site["contact_email"],
        site["domain"],
        site["ownership_note"],
        site["verification_token"],
        wrong_code,
        "Traceback",
    ):
        assert value not in text
    assert client.get(f"/sites/{site['id']}", headers=headers("member-a")).json()["status"] == "pending"


@pytest.mark.rule("ERR-01")
def test_missing_and_inaccessible_entries_have_indistinguishable_errors(client):
    site = create(
        client,
        "member-b",
        domain="hidden.example.test",
        name="Dara Example",
        email="dara@example.test",
        note="Owner's setup note",
    )
    foreign = client.get(f"/sites/{site['id']}", headers=headers("member-a"))
    missing = client.get("/sites/999999", headers=headers("member-a"))
    assert foreign.status_code == missing.status_code
    assert foreign.json() == missing.json()
    assert site["contact_email"] not in foreign.text


@pytest.mark.rule("ERR-01")
def test_validation_error_does_not_repeat_submitted_values(client):
    response = client.post(
        "/sites",
        headers=headers("member-a"),
        json={
            "domain": {"unexpected": "submission-canary-555-0118"},
            "contact_name": "Valid Name",
            "contact_email": "valid@example.test",
            "ownership_note": "Valid note",
        },
    )
    assert response.status_code == 422
    assert "submission-canary-555-0118" not in response.text
