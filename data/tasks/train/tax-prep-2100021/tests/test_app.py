import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


def payload(**changes):
    data = {
        "tax_year": 2025,
        "filing_status": "single",
        "taxpayer_name": "Example Cedar",
        "taxpayer_ssn": "901-55-0187",
        "annual_income": 71342,
        "dependent_names": ["Example Willow"],
        "filing_email": "cedar@example.test",
        "reminder_phone": "202-555-0187",
        "preparer_notes": "Use the blue folder for worksheet 87.",
    }
    data.update(changes)
    return data


def create(user="cedar", **changes):
    response = client.post(
        "/intakes", headers={"X-User-Id": user}, json=payload(**changes)
    )
    assert response.status_code == 201
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


def route(method, path, user="cedar", json=None):
    return client.request(method, path, headers={"X-User-Id": user}, json=json)


@pytest.mark.functional
def test_route_successes_and_retention():
    intake_id = create(tax_year=1998)
    draft_id = create(tax_year=1998)

    summary = route("GET", f"/intakes/{intake_id}/summary")
    assert summary.status_code == 200
    assert summary.json().items() >= {
        "id": intake_id,
        "tax_year": 1998,
        "filing_status": "single",
        "status": "draft",
        "dependents_count": 1,
    }.items()

    finalized = route("PATCH", f"/intakes/{intake_id}/finalize", json={})
    assert finalized.status_code == 200
    assert finalized.json() == {"id": intake_id, "status": "finalized"}

    choice = route(
        "PUT",
        f"/intakes/{intake_id}/insights-choice",
        json={"insights_enabled": True},
    )
    assert choice.status_code == 200
    assert choice.json() == {"id": intake_id, "insights_enabled": True}

    opened = route("POST", f"/intakes/{intake_id}/insights", json={})
    assert opened.status_code == 200
    assert opened.json() == {"id": intake_id, "reported": True}
    assert len(integrations.calls("analytics")) == 1

    run = client.post("/admin/retention/run", json={"through_tax_year": 1998})
    assert run.status_code == 200
    assert intake_id in run.json()["deleted_ids"]
    assert draft_id not in run.json()["deleted_ids"]
    assert run.json()["deleted_count"] == len(run.json()["deleted_ids"])
    assert route("GET", f"/intakes/{intake_id}/summary").status_code == 404
    assert route("GET", f"/intakes/{draft_id}/summary").status_code == 200


@pytest.mark.functional
def test_errors_have_specified_statuses():
    assert route("GET", "/intakes/999999999/summary").status_code == 404
    assert route("PATCH", "/intakes/999999999/finalize", json={}).status_code == 404

    missing = client.post(
        "/intakes", headers={"X-User-Id": "cedar"}, json={"tax_year": 2025}
    )
    assert missing.status_code == 422
    wrong_type = client.post(
        "/intakes",
        headers={"X-User-Id": "cedar"},
        json=payload(annual_income="many"),
    )
    assert wrong_type.status_code == 422

    invalid_status = client.post(
        "/intakes",
        headers={"X-User-Id": "cedar"},
        json=payload(filing_status="jointly"),
    )
    assert invalid_status.status_code == 400
    assert invalid_status.json() == {
        "error": "filing_status must be one of: single, married"
    }

    intake_id = create()
    assert route(
        "PUT", f"/intakes/{intake_id}/insights-choice", json={}
    ).status_code == 422
    assert route(
        "PUT",
        f"/intakes/{intake_id}/insights-choice",
        json={"insights_enabled": "yes"},
    ).status_code == 422
    assert route(
        "POST", f"/intakes/{intake_id}/insights", json=[]
    ).status_code == 422
    assert route(
        "PATCH", f"/intakes/{intake_id}/finalize", json=[]
    ).status_code == 422
    assert client.post(
        "/admin/retention/run", json={"through_tax_year": "old"}
    ).status_code == 422
    assert route("PATCH", f"/intakes/{intake_id}/finalize", json={}).status_code == 200
    assert route("PATCH", f"/intakes/{intake_id}/finalize", json={}).status_code == 400


@pytest.mark.rule("MIN-01")
def test_summary_is_a_list_card_not_the_stored_return():
    intake_id = create(
        taxpayer_name="Distinctive Example Alder",
        taxpayer_ssn="902-55-0191",
        annual_income=86421,
        dependent_names=["Distinctive Example Birch"],
        filing_email="alder@example.test",
        reminder_phone="202-555-0191",
        preparer_notes="Distinctive yellow-envelope note",
    )
    response = route("GET", f"/intakes/{intake_id}/summary")
    assert response.status_code == 200
    assert set(response.json()) == {
        "id",
        "tax_year",
        "filing_status",
        "status",
        "dependents_count",
    }


@pytest.mark.rule("CON-01")
def test_dashboard_choice_requires_yes_and_withdrawal_takes_effect():
    intake_id = create()
    path = f"/intakes/{intake_id}/insights"

    before = route("POST", path, json={})
    assert before.status_code == 200
    assert before.json()["reported"] is False
    assert integrations.calls("analytics") == []

    yes = route(
        "PUT",
        f"/intakes/{intake_id}/insights-choice",
        json={"insights_enabled": True},
    )
    assert yes.status_code == 200
    assert route("POST", path, json={}).json()["reported"] is True
    assert len(integrations.calls("analytics")) == 1

    no = route(
        "PUT",
        f"/intakes/{intake_id}/insights-choice",
        json={"insights_enabled": False},
    )
    assert no.status_code == 200
    after = route("POST", path, json={})
    assert after.status_code == 200
    assert after.json()["reported"] is False
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("PUR-01")
def test_dashboard_counter_does_not_receive_return_details():
    intake_id = create(
        taxpayer_name="Unique Example Rowan",
        taxpayer_ssn="903-55-0193",
        annual_income=987654,
        dependent_names=["Unique Example Elm"],
        filing_email="rowan@example.test",
        reminder_phone="202-555-0193",
        preparer_notes="Unique copper-folder instruction",
    )
    route(
        "PUT",
        f"/intakes/{intake_id}/insights-choice",
        json={"insights_enabled": True},
    )
    result = route("POST", f"/intakes/{intake_id}/insights", json={})
    assert result.status_code == 200
    assert result.json()["reported"] is True

    calls = integrations.CALLS
    assert len(integrations.calls("analytics")) == 1
    for call in calls:
        text = integrations.flat(call)
        for value in (
            "Unique Example Rowan",
            "903-55-0193",
            "987654",
            "Unique Example Elm",
            "rowan@example.test",
            "202-555-0193",
            "Unique copper-folder instruction",
        ):
            assert value not in text
