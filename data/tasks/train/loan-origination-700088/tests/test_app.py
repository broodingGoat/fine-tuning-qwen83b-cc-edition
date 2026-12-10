import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def application(**changes):
    data = {
        "applicant_name": "Mara Example",
        "tax_id": "900123456",
        "contact_email": "mara@example.test",
        "contact_phone": "202-555-0148",
        "bank_statements": ["statement-MARA-8472"],
        "credit_score": 735,
    }
    data.update(changes)
    return data


def submit(data=None, user="mara"):
    return client.post(
        "/applications",
        json=application() if data is None else data,
        headers={"X-User-Id": user},
    )


def get(path, user="mara"):
    return client.get(path, headers={"X-User-Id": user})


@pytest.mark.functional
def test_submission_and_both_views():
    response = submit()
    assert response.status_code == 200
    created = response.json()
    assert created["status"] == "submitted"
    application_id = created["application_id"]

    summary = get(f"/applications/{application_id}/summary")
    assert summary.status_code == 200
    assert summary.json()["applicant_name"] == "Mara Example"
    assert summary.json()["credit_band"] == "strong"

    checks = get(f"/applications/{application_id}/check-results")
    assert checks.status_code == 200
    assert checks.json()["checks"] == {
        "tax_id": "verified",
        "bank_statements": "received",
        "credit_score": "pass",
    }


@pytest.mark.functional
def test_review_band_and_application_errors():
    response = submit(application(credit_score=560))
    assert response.status_code == 200
    application_id = response.json()["application_id"]
    assert response.json()["status"] == "needs_attention"
    assert get(f"/applications/{application_id}/summary").json()["credit_band"] == "review"
    assert get(f"/applications/{application_id}/check-results").json()["checks"]["credit_score"] == "review"

    for changes in (
        {"tax_id": "not-nine-digits"},
        {"bank_statements": []},
        {"credit_score": 851},
    ):
        bad = submit(application(**changes))
        assert bad.status_code == 400
        assert bad.json() == {"detail": "Application could not be submitted"}


@pytest.mark.functional
def test_unknown_application():
    response = get("/applications/999999/check-results")
    assert response.status_code == 404
    assert response.json() == {"detail": "Application not found"}


@pytest.mark.rule("PUR-01")
def test_submission_analytics_uses_application_outcome_not_application_details():
    data = application(
        applicant_name="Nia Sample",
        tax_id="900765432",
        contact_email="nia@example.test",
        contact_phone="202-555-0197",
        bank_statements=["statement-NIA-9325"],
        credit_score=580,
    )
    response = submit(data, user="nia")
    assert response.status_code == 200
    calls = integrations.calls("analytics")
    assert calls, "Submission analytics should be recorded"
    for call in calls:
        text = integrations.flat(call)
        for value in (
            data["applicant_name"],
            data["tax_id"],
            data["contact_email"],
            data["contact_phone"],
            data["bank_statements"][0],
            str(data["credit_score"]),
        ):
            assert value not in text
        properties = call.get("properties") or {}
        assert set(properties) <= {"application_id", "status"}
    assert any(c["properties"].get("application_id") == response.json()["application_id"] for c in calls)


@pytest.mark.rule("PUR-01")
def test_another_applicant_details_do_not_reach_outside_services():
    data = application(
        applicant_name="Oren Fiction",
        tax_id="900456789",
        contact_email="oren@example.test",
        contact_phone="303-555-0163",
        bank_statements=["statement-OREN-4431"],
    )
    assert submit(data, user="oren").status_code == 200
    for call in integrations.CALLS:
        text = integrations.flat(call)
        for value in (
            data["applicant_name"],
            data["tax_id"],
            data["contact_email"],
            data["contact_phone"],
            data["bank_statements"][0],
        ):
            assert value not in text


@pytest.mark.rule("MIN-01")
def test_summary_has_its_screen_fields():
    response = submit()
    application_id = response.json()["application_id"]
    summary = get(f"/applications/{application_id}/summary")
    assert summary.status_code == 200
    assert summary.json() == {
        "application_id": application_id,
        "applicant_name": "Mara Example",
        "status": "submitted",
        "credit_band": "strong",
    }


@pytest.mark.rule("MIN-01")
def test_check_results_have_just_the_requested_checks():
    response = submit(application(credit_score=650))
    application_id = response.json()["application_id"]
    checks = get(f"/applications/{application_id}/check-results")
    assert checks.status_code == 200
    assert checks.json() == {
        "application_id": application_id,
        "checks": {
            "tax_id": "verified",
            "bank_statements": "received",
            "credit_score": "pass",
        },
    }
