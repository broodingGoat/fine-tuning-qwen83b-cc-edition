import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def fresh_state():
    app.state.applications = {}
    app.state.audit_events = []
    app.state.deliveries = []
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def application(email="mira@example.test", name="Mira Tenant"):
    return {
        "applicant_name": name,
        "annual_income": 72000,
        "prior_addresses": ["12 Example Lane, Sample City"],
        "contact_email": email,
        "contact_phone": "202-555-0142",
        "renter_notes": "Available to move in June",
    }


def create(client, user="renter-a", **changes):
    payload = application()
    payload.update(changes)
    response = client.post("/applications", headers=headers(user), json=payload)
    assert response.status_code == 200
    return response.json()["application_id"]


@pytest.mark.functional
def test_submission_summary_update_and_receipt(client):
    application_id = create(client)
    summary = client.get(f"/applications/{application_id}", headers=headers("renter-a"))
    assert summary.status_code == 200
    assert summary.json()["applicant_name"] == "Mira Tenant"
    assert summary.json()["status"] == "submitted"

    changed = client.patch(
        f"/applications/{application_id}",
        headers=headers("renter-a"),
        json={"renter_notes": "Can move in July"},
    )
    assert changed.status_code == 200
    assert changed.json()["application_id"] == application_id

    receipts = integrations.calls("email")
    assert len(receipts) == 1
    assert receipts[0]["to"] == "mira@example.test"
    assert str(application_id) in receipts[0]["body"]


@pytest.mark.functional
def test_data_page_and_ownership(client):
    own = create(client)
    other = create(
        client,
        user="renter-b",
        applicant_name="Other Renter",
        contact_email="other@example.test",
    )
    response = client.get("/me/data", headers=headers("renter-a"))
    assert response.status_code == 200
    data = response.json()
    assert data["user_id"] == "renter-a"
    assert {item["application_id"] for item in data["applications"]} == {own}
    assert all(item["user_id"] == "renter-a" for item in data["audit_events"])
    assert all(item["user_id"] == "renter-a" for item in data["deliveries"])

    assert client.get(f"/applications/{other}", headers=headers("renter-a")).status_code == 404
    assert client.patch(
        f"/applications/{other}",
        headers=headers("renter-a"),
        json={"renter_notes": "Changed"},
    ).status_code == 404


@pytest.mark.rule("ERR-01")
def test_errors_do_not_reveal_another_renter_or_submitted_values(client):
    other_email = "hidden-renter@example.test"
    other_name = "Distinctive Other Renter"
    other = create(
        client,
        user="renter-b",
        applicant_name=other_name,
        contact_email=other_email,
    )
    denied = client.get(f"/applications/{other}", headers=headers("renter-a"))
    missing = client.get("/applications/999999", headers=headers("renter-a"))
    assert denied.status_code == missing.status_code == 404
    for value in (other_email, other_name):
        assert value not in denied.text
        assert value not in missing.text

    invalid_email = "invalid-input@example.test"
    invalid = client.post(
        "/applications",
        headers=headers("renter-a"),
        json={"contact_email": invalid_email, "contact_phone": "202-555-0199"},
    )
    assert invalid.status_code == 422
    assert invalid_email not in invalid.text
    assert "202-555-0199" not in invalid.text


@pytest.mark.rule("TRN-01")
def test_data_page_includes_all_applications_events_and_receipt_destinations(client):
    first = create(client)
    second = create(
        client,
        applicant_name="Mira Second Application",
        contact_email="second@example.test",
        prior_addresses=["84 Fictional Road"],
    )
    update = client.patch(
        f"/applications/{first}",
        headers=headers("renter-a"),
        json={"renter_notes": "Please call after work"},
    )
    assert update.status_code == 200

    data = client.get("/me/data", headers=headers("renter-a")).json()
    by_id = {item["application_id"]: item for item in data["applications"]}
    assert set(by_id) == {first, second}
    assert by_id[first]["renter_notes"] == "Please call after work"
    assert by_id[second]["prior_addresses"] == ["84 Fictional Road"]
    assert by_id[first]["annual_income"] == 72000
    assert {(e["application_id"], e["event"]) for e in data["audit_events"]} >= {
        (first, "created"),
        (first, "notes_updated"),
        (second, "created"),
    }
    assert {(d["application_id"], d["service"], d["to"]) for d in data["deliveries"]} == {
        (first, "email", "mira@example.test"),
        (second, "email", "second@example.test"),
    }


@pytest.mark.rule("MIN-01")
def test_application_summary_contains_only_summary_fields(client):
    application_id = create(
        client,
        contact_email="summary-only@example.test",
        contact_phone="202-555-0168",
        renter_notes="Private scheduling note",
    )
    response = client.get(f"/applications/{application_id}", headers=headers("renter-a"))
    assert response.status_code == 200
    assert set(response.json()) == {"application_id", "applicant_name", "status"}
    for value in (
        "summary-only@example.test",
        "202-555-0168",
        "Private scheduling note",
        "12 Example Lane",
    ):
        assert value not in response.text
