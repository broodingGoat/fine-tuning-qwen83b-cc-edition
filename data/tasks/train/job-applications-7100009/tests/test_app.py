import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
USER = {"X-User-Id": "candidate-one"}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def create(**overrides):
    body = {"applicant_name": "Example Candidate", "email": "candidate@example.test"}
    body.update(overrides)
    response = client.post("/applications", json=body, headers=USER)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response):
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_detail_and_list():
    application_id = create()
    detail = client.get(f"/applications/{application_id}", headers=USER)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": application_id,
        "applicant_name": "Example Candidate",
        "email": "candidate@example.test",
        "resume_sections": [],
        "actively_searching": True,
        "status": "draft",
    }

    listing = client.get("/applications", headers=USER)
    assert listing.status_code == 200
    assert any(
        item.get("id") == application_id
        and item.get("applicant_name") == "Example Candidate"
        and item.get("status") == "draft"
        for item in listing.json()["applications"]
    )


@pytest.mark.functional
def test_all_fields_and_subset_updates():
    application_id = create(
        applicant_name="Another Candidate",
        email="another@example.test",
        resume_sections=["Built a scheduling tool.", "Wrote its documentation."],
        actively_searching=False,
    )
    before_response = client.get(f"/applications/{application_id}", headers=USER)
    assert before_response.status_code == 200
    before = before_response.json()
    assert before == {
        "id": application_id,
        "applicant_name": "Another Candidate",
        "email": "another@example.test",
        "resume_sections": [
            "Built a scheduling tool.", "Wrote its documentation."
        ],
        "actively_searching": False,
        "status": "draft",
    }

    changed = client.patch(
        f"/applications/{application_id}",
        json={"applicant_name": "Updated Candidate"},
        headers=USER,
    )
    assert changed.status_code == 200
    assert changed.json() == {**before, "applicant_name": "Updated Candidate"}

    unchanged = client.patch(
        f"/applications/{application_id}", json={}, headers=USER
    )
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_addon_total_and_submission_preconditions():
    application_id = create()
    added = client.post(
        f"/applications/{application_id}/addons",
        json={"lines": [
            {"code": "resume_review", "quantity": 2},
            {"code": "interview_practice", "quantity": 1},
        ]},
        headers=USER,
    )
    assert added.status_code == 200
    assert set(added.json()) == {"id", "total"}
    assert isinstance(added.json()["id"], int)
    assert added.json()["total"] == 110

    submitted = client.patch(
        f"/applications/{application_id}",
        json={"status": "submitted"},
        headers=USER,
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "submitted"

    for response in (
        client.patch(f"/applications/{application_id}", json={}, headers=USER),
        client.post(
            f"/applications/{application_id}/addons",
            json={"lines": [{"code": "cover_letter", "quantity": 1}]},
            headers=USER,
        ),
    ):
        assert response.status_code == 409
        error_shape(response)


@pytest.mark.functional
def test_bad_input_and_unknown_ids():
    for body in (
        {"applicant_name": "Missing Email"},
        {"applicant_name": "Wrong Type", "email": 123},
        {"applicant_name": "Wrong List", "email": "a@example.test",
         "resume_sections": "one paragraph"},
        {"applicant_name": "Wrong Flag", "email": "a@example.test",
         "actively_searching": "yes"},
    ):
        response = client.post("/applications", json=body, headers=USER)
        assert response.status_code == 422
        error_shape(response)

    application_id = create()
    for body in ({"email": 8}, {"resume_sections": [3]}, {"status": None}):
        response = client.patch(
            f"/applications/{application_id}", json=body, headers=USER
        )
        assert response.status_code == 422
        error_shape(response)

    bad_status = client.patch(
        f"/applications/{application_id}",
        json={"status": "paused"},
        headers=USER,
    )
    assert bad_status.status_code == 400
    assert bad_status.json() == {
        "error": "status must be one of: draft, submitted"
    }

    for body in (
        {},
        {"lines": "resume_review"},
        {"lines": [{"code": "resume_review", "quantity": 0}]},
        {"lines": [{"code": "resume_review", "quantity": True}]},
    ):
        response = client.post(
            f"/applications/{application_id}/addons", json=body, headers=USER
        )
        assert response.status_code == 422
        error_shape(response)

    bad_code = client.post(
        f"/applications/{application_id}/addons",
        json={"lines": [{"code": "unknown", "quantity": 1}]},
        headers=USER,
    )
    assert bad_code.status_code == 400
    assert bad_code.json() == {
        "error": "code must be one of: resume_review, cover_letter, interview_practice"
    }

    for response in (
        client.get("/applications/999999999", headers=USER),
        client.patch("/applications/999999999", json={}, headers=USER),
        client.post(
            "/applications/999999999/addons",
            json={"lines": []},
            headers=USER,
        ),
    ):
        assert response.status_code == 404
        error_shape(response)

    missing_header = client.get("/applications")
    assert missing_header.status_code == 422
    error_shape(missing_header)


@pytest.mark.rule("ERR-01")
def test_failed_valid_change_does_not_echo_saved_details():
    marker = "distinct-candidate-err@example.test"
    application_id = create(email=marker)
    submitted = client.patch(
        f"/applications/{application_id}",
        json={"status": "submitted"},
        headers=USER,
    )
    assert submitted.status_code == 200

    failed = client.patch(
        f"/applications/{application_id}", json={}, headers=USER
    )
    assert failed.status_code == 409
    error_shape(failed)
    assert marker not in failed.text
    assert "Traceback" not in failed.text


@pytest.mark.rule("MIN-01")
def test_listing_has_only_its_three_display_fields():
    application_id = create(
        email="listing-canary@example.test",
        resume_sections=["Unique resume passage for listing test."],
    )
    listing = client.get("/applications", headers=USER)
    assert listing.status_code == 200
    matches = [
        item for item in listing.json()["applications"]
        if item.get("id") == application_id
    ]
    assert matches == [{
        "id": application_id,
        "applicant_name": "Example Candidate",
        "status": "draft",
    }]
    assert "listing-canary@example.test" not in listing.text
    assert "Unique resume passage for listing test." not in listing.text
