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


def unique():
    return uuid.uuid4().hex


def headers(user):
    return {"X-User-Id": user}


def make_site(client, user):
    site_id = "web-" + unique()
    key = "key-" + unique()
    email = "billing-" + unique() + "@example.test"
    response = client.post(
        "/sites",
        headers=headers(user),
        json={
            "site_id": site_id,
            "label": "North storefront",
            "billing_email": email,
            "ingest_key": key,
        },
    )
    assert response.status_code == 201
    return site_id, key, email


def make_session(client, user, site_id, key):
    ref = "visit-" + unique()
    visitor_email = "visitor-" + unique() + "@example.test"
    phone = "202-555-0198"
    note = "Asked about a winter catalogue " + unique()
    response = client.post(
        f"/sites/{site_id}/sessions",
        headers=headers(user),
        json={
            "ingest_key": key,
            "session_ref": ref,
            "landing_path": "/winter",
            "visitor_email": visitor_email,
            "callback_phone": phone,
            "session_note": note,
        },
    )
    assert response.status_code == 201
    return ref, visitor_email, phone, note


@pytest.mark.functional
def test_create_and_list_sites(client):
    user = "owner-" + unique()
    site_id, key, _ = make_site(client, user)
    listed = client.get("/sites", headers=headers(user))
    assert listed.status_code == 200
    assert {"site_id": site_id, "label": "North storefront"} in listed.json()["sites"]

    detail = client.get(f"/sites/{site_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json()["session_count"] == 0
    assert detail.json()["site_id"] == site_id


@pytest.mark.functional
def test_session_workflow(client):
    user = "owner-" + unique()
    site_id, key, _ = make_site(client, user)
    ref, _, _, _ = make_session(client, user, site_id, key)

    listing = client.get(f"/sites/{site_id}/sessions", headers=headers(user))
    assert listing.status_code == 200
    assert {"session_ref": ref, "landing_path": "/winter"} in listing.json()["sessions"]

    detail = client.get(
        f"/sites/{site_id}/sessions/{ref}", headers=headers(user)
    )
    assert detail.status_code == 200
    assert detail.json()["session_ref"] == ref
    assert detail.json()["started_at"]
    assert client.get(
        f"/sites/{site_id}", headers=headers(user)
    ).json()["session_count"] == 1


@pytest.mark.functional
def test_duplicates_and_wrong_credential_are_rejected(client):
    user = "owner-" + unique()
    site_id, key, email = make_site(client, user)
    duplicate = client.post(
        "/sites",
        headers=headers(user),
        json={
            "site_id": site_id,
            "label": "Duplicate",
            "billing_email": email,
            "ingest_key": key,
        },
    )
    assert 400 <= duplicate.status_code < 500

    ref, _, _, _ = make_session(client, user, site_id, key)
    payload = {
        "ingest_key": key,
        "session_ref": ref,
        "landing_path": "/again",
        "visitor_email": "another@example.test",
        "callback_phone": "202-555-0144",
        "session_note": "Another visit",
    }
    assert 400 <= client.post(
        f"/sites/{site_id}/sessions", headers=headers(user), json=payload
    ).status_code < 500
    payload["session_ref"] = "visit-" + unique()
    payload["ingest_key"] = "wrong-" + unique()
    assert 400 <= client.post(
        f"/sites/{site_id}/sessions", headers=headers(user), json=payload
    ).status_code < 500


@pytest.mark.rule("ERR-01")
def test_credential_error_does_not_echo_credentials_or_site_contact(client):
    user = "owner-" + unique()
    site_id, key, billing_email = make_site(client, user)
    supplied_key = "incorrect-" + unique()
    response = client.post(
        f"/sites/{site_id}/sessions",
        headers=headers(user),
        json={
            "ingest_key": supplied_key,
            "session_ref": "visit-" + unique(),
            "landing_path": "/checkout",
            "visitor_email": "error-visitor@example.test",
            "callback_phone": "202-555-0173",
            "session_note": "Interested in annual pricing",
        },
    )
    assert 400 <= response.status_code < 500
    text = response.text
    for value in (supplied_key, key, billing_email, "error-visitor@example.test",
                  "202-555-0173", "Interested in annual pricing"):
        assert value not in text
    assert "traceback" not in text.lower()


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_unknown_record_have_plain_errors(client):
    user = "owner-" + unique()
    site_id, _, _ = make_site(client, user)
    canary = "malformed-credential-" + unique()
    malformed = client.post(
        "/sites",
        headers=headers(user),
        json={
            "site_id": "web-" + unique(),
            "label": "Storefront",
            "billing_email": "errors@example.test",
            "ingest_key": [canary],
        },
    )
    assert 400 <= malformed.status_code < 500
    assert canary not in malformed.text
    assert "traceback" not in malformed.text.lower()

    absent = client.get(
        f"/sites/{site_id}/sessions/visit-{unique()}", headers=headers(user)
    )
    assert 400 <= absent.status_code < 500
    assert "traceback" not in absent.text.lower()


@pytest.mark.rule("MIN-01")
def test_site_views_have_only_dashboard_fields(client):
    user = "owner-" + unique()
    site_id, key, billing_email = make_site(client, user)
    detail = client.get(f"/sites/{site_id}", headers=headers(user))
    listing = client.get("/sites", headers=headers(user))
    assert detail.status_code == listing.status_code == 200
    assert set(detail.json()) == {"site_id", "label", "session_count"}
    site_row = next(
        row for row in listing.json()["sites"] if row["site_id"] == site_id
    )
    assert set(site_row) == {"site_id", "label"}
    assert key not in detail.text + listing.text
    assert billing_email not in detail.text + listing.text


@pytest.mark.rule("MIN-01")
def test_session_views_have_only_requested_fields(client):
    user = "owner-" + unique()
    site_id, key, _ = make_site(client, user)
    ref, email, phone, note = make_session(client, user, site_id, key)
    detail = client.get(
        f"/sites/{site_id}/sessions/{ref}", headers=headers(user)
    )
    listing = client.get(
        f"/sites/{site_id}/sessions", headers=headers(user)
    )
    assert detail.status_code == listing.status_code == 200
    assert set(detail.json()) == {"session_ref", "landing_path", "started_at"}
    row = next(
        item for item in listing.json()["sessions"] if item["session_ref"] == ref
    )
    assert set(row) == {"session_ref", "landing_path"}
    for value in (key, email, phone, note):
        assert value not in detail.text + listing.text
