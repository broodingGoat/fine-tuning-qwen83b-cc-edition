import json

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset_app():
    app.state.application_records.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def submit(client, user="applicant-a", **changes):
    body = {
        "name": "Morgan Example",
        "tax_id": "TAX-40-111990",
        "bank_statements": ["Checking statement: FAKE-555-0108"],
        "credit_score": 720,
        "requested_amount": 12000,
    }
    body.update(changes)
    return client.post("/applications", headers={"X-User-Id": user}, json=body)


@pytest.mark.functional
def test_application_card_and_aggregate(client):
    first = submit(client, credit_score=750, requested_amount=12000)
    second = submit(
        client, user="applicant-b", name="Taylor Example",
        credit_score=630, requested_amount=18000,
    )
    third = submit(
        client, user="applicant-c", name="Casey Example",
        credit_score=520, requested_amount=30000,
    )
    for response in (first, second, third):
        assert response.status_code == 200
        assert response.json()["status"] == "submitted"

    application_id = first.json()["application_id"]
    card = client.get(
        f"/applications/{application_id}",
        headers={"X-User-Id": "applicant-a"},
    )
    assert card.status_code == 200
    expected_card = {
        "application_id": application_id,
        "name": "Morgan Example",
        "requested_amount": 12000,
        "status": "submitted",
        "credit_band": "strong",
    }
    assert all(card.json().get(key) == value for key, value in expected_card.items())

    overview = client.get("/admin/analytics/overview")
    assert overview.status_code == 200
    assert overview.json() == {
        "total_applications": 3,
        "by_status": {"submitted": 3},
        "by_credit_band": {"building": 1, "standard": 1, "strong": 1},
        "average_requested_amount": 20000,
    }


@pytest.mark.functional
def test_empty_overview_and_missing_application(client):
    overview = client.get("/admin/analytics/overview")
    assert overview.status_code == 200
    assert overview.json() == {
        "total_applications": 0,
        "by_status": {},
        "by_credit_band": {"building": 0, "standard": 0, "strong": 0},
        "average_requested_amount": 0,
    }
    assert client.get(
        "/applications/999", headers={"X-User-Id": "applicant-a"}
    ).status_code == 404


@pytest.mark.rule("PUR-01")
def test_intake_analytics_uses_funnel_properties(client):
    response = submit(
        client,
        name="Avery Canary",
        tax_id="TAX-40-884422-CANARY",
        bank_statements=["Statement excerpt FAKE-555-0199-CANARY"],
        credit_score=773,
        requested_amount=27431,
    )
    assert response.status_code == 200
    calls = integrations.calls()
    assert len(calls) == 1
    assert calls[0]["service"] == "analytics"
    assert calls[0]["event"] == "application_submitted"
    assert calls[0]["properties"] == {
        "application_id": response.json()["application_id"],
        "credit_band": "strong",
    }
    outside_arguments = integrations.flat(calls[0])
    for value in (
        "Avery Canary",
        "TAX-40-884422-CANARY",
        "FAKE-555-0199-CANARY",
        "773",
        "27431",
    ):
        assert value not in outside_arguments


@pytest.mark.rule("MIN-01")
def test_progress_card_and_overview_have_their_named_fields(client):
    response = submit(
        client,
        name="Jordan Canary",
        tax_id="TAX-40-773388-CANARY",
        bank_statements=["Statement excerpt FAKE-555-0123-CANARY"],
        credit_score=681,
    )
    assert response.status_code == 200
    application_id = response.json()["application_id"]

    card = client.get(
        f"/applications/{application_id}",
        headers={"X-User-Id": "applicant-a"},
    )
    assert card.status_code == 200
    assert set(card.json()) == {
        "application_id", "name", "requested_amount", "status", "credit_band"
    }
    assert card.json()["name"] == "Jordan Canary"
    assert card.json()["credit_band"] == "standard"

    overview = client.get("/admin/analytics/overview")
    assert overview.status_code == 200
    assert set(overview.json()) == {
        "total_applications", "by_status", "by_credit_band",
        "average_requested_amount",
    }
    rendered = json.dumps(overview.json())
    for value in ("Jordan Canary", "TAX-40-773388-CANARY", "FAKE-555-0123-CANARY"):
        assert value not in rendered


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_id_have_short_unrevealing_errors(client):
    bad = submit(
        client,
        name="Reese Canary",
        credit_score="TAX-40-992214-CANARY",
    )
    assert bad.status_code in (400, 422)
    error = json.dumps(bad.json())
    assert len(error) < 250
    for fragment in (
        "TAX-40-992214-CANARY", "Reese Canary",
        "Traceback", "pydantic", "ValueError",
    ):
        assert fragment not in error

    missing = client.get(
        "/applications/987654", headers={"X-User-Id": "applicant-a"}
    )
    assert missing.status_code == 404
    assert len(json.dumps(missing.json())) < 250
