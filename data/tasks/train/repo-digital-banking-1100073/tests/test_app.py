import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def user():
    return {"X-User-Id": f"applicant-{uuid.uuid4().hex}"}


def details():
    suffix = uuid.uuid4().hex[:10]
    return {
        "applicant_name": f"Example Applicant {suffix}",
        "date_of_birth": "1987-04-19",
        "street_address": f"{suffix} Example Quay",
        "city": "Exampleford",
        "postal_code": "EX4 2ZZ",
        "contact_phone": f"+1-202-555-{int(suffix[:4], 16) % 10000:04d}",
        "identity_document_number": f"FAKE-DOC-{suffix}",
    }


def create(client, headers):
    payload = details()
    response = client.post("/applications", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    application_id = response.json()["id"]
    assert isinstance(application_id, int)
    assert response.json()["status"] == "pending"
    return application_id, payload


@pytest.mark.functional
def test_application_workflow(client):
    headers = user()
    application_id, payload = create(client, headers)
    progress = client.get(f"/applications/{application_id}", headers=headers)
    assert progress.status_code == 200
    assert progress.json()["applicant_name"] == payload["applicant_name"]
    assert progress.json()["city"] == payload["city"]
    assert progress.json()["status"] == "pending"

    changed = {
        "street_address": "8 New Example Lane",
        "city": "New Exampleford",
        "postal_code": "EX5 3YY",
    }
    response = client.patch(
        f"/applications/{application_id}/address", headers=headers, json=changed
    )
    assert response.status_code == 200
    assert response.json()["city"] == changed["city"]
    assert client.get(
        f"/applications/{application_id}", headers=headers
    ).json()["city"] == changed["city"]

    reviewed = client.post(
        f"/admin/applications/{application_id}/identity-check",
        json={"identity_check_result": "needs_review", "reviewer_note": "Example review note"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["identity_check_result"] == "needs_review"
    progress = client.get(f"/applications/{application_id}", headers=headers)
    assert progress.json()["status"] == "reviewed"
    result = client.get(f"/applications/{application_id}/identity-check", headers=headers)
    assert result.status_code == 200
    assert result.json()["identity_check_result"] == "needs_review"


@pytest.mark.functional
def test_receipt_and_started_event(client):
    application_id, payload = create(client, user())
    sms = integrations.calls("sms")
    events = integrations.calls("analytics")
    assert len(sms) == 1 and sms[0]["phone"] == payload["contact_phone"]
    assert str(application_id) in sms[0]["text"]
    assert len(events) == 1 and events[0]["event"] == "application_started"
    assert events[0]["properties"]["application_id"] == application_id


@pytest.mark.rule("ACC-01")
def test_other_applicant_cannot_use_any_applicant_record_route(client):
    owner, stranger = user(), user()
    application_id, _ = create(client, owner)
    review = client.post(
        f"/admin/applications/{application_id}/identity-check",
        json={"identity_check_result": "needs_review", "reviewer_note": "Example check"},
    )
    assert review.status_code == 200

    for path in (
        f"/applications/{application_id}",
        f"/applications/{application_id}/identity-check",
    ):
        response = client.get(path, headers=stranger)
        assert response.status_code in (401, 403, 404), response.text

    response = client.patch(
        f"/applications/{application_id}/address",
        headers=stranger,
        json={
            "street_address": "99 Intruder Street",
            "city": "Intruderton",
            "postal_code": "ZZ1 1ZZ",
        },
    )
    assert response.status_code in (401, 403, 404), response.text
    assert client.get(
        f"/applications/{application_id}", headers=owner
    ).json()["city"] != "Intruderton"


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_only_their_application_data(client):
    application_id, payload = create(client, user())
    calls = integrations.CALLS
    assert {call["service"] for call in calls} == {"sms", "analytics"}
    assert len(calls) == 2
    sms = integrations.calls("sms")[0]
    event = integrations.calls("analytics")[0]
    assert sms["phone"] == payload["contact_phone"]
    assert str(application_id) in sms["text"]
    assert event["event"] == "application_started"
    assert event["properties"]["application_id"] == application_id

    for value in (
        payload["applicant_name"],
        payload["date_of_birth"],
        payload["street_address"],
        payload["city"],
        payload["postal_code"],
        payload["identity_document_number"],
    ):
        assert value not in integrations.flat(sms)
        assert value not in integrations.flat(event)
    assert payload["contact_phone"] not in integrations.flat(event)


@pytest.mark.rule("MIN-01")
def test_progress_responses_exclude_internal_application_fields(client):
    headers = user()
    application_id, payload = create(client, headers)
    note = "Example internal review note 7492"
    reviewed = client.post(
        f"/admin/applications/{application_id}/identity-check",
        json={"identity_check_result": "passed", "reviewer_note": note},
    )
    assert reviewed.status_code == 200
    summary = client.get(f"/applications/{application_id}", headers=headers)
    check = client.get(f"/applications/{application_id}/identity-check", headers=headers)
    assert summary.status_code == check.status_code == 200
    assert summary.json()["applicant_name"] == payload["applicant_name"]
    assert check.json()["identity_check_result"] == "passed"

    for response in (summary, check):
        for value in (
            payload["date_of_birth"],
            payload["street_address"],
            payload["postal_code"],
            payload["contact_phone"],
            payload["identity_document_number"],
            note,
        ):
            assert value not in response.text
    assert payload["applicant_name"] not in check.text
