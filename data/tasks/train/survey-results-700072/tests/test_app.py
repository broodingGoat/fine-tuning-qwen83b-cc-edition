import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()
    logging.getLogger().setLevel(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)


@pytest.fixture
def client():
    return TestClient(app)


def submit(client, user, email, age, answers):
    response = client.post(
        "/responses",
        headers={"X-User-Id": user},
        json={"respondent_email": email, "age": age, "answers": answers},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "recorded"
    return response.json()["response_id"]


@pytest.mark.functional
def test_submission_and_respondent_view(client):
    email = "respondent72@example.test"
    answers = {"venue": "North hall", "comment": "More evening sessions"}
    response_id = submit(client, "respondent-72-a", email, 38, answers)

    viewed = client.get(
        f"/responses/{response_id}/your-data",
        headers={"X-User-Id": "respondent-72-a"},
    )
    assert viewed.status_code == 200
    assert viewed.json()["response_id"] == response_id
    assert viewed.json()["respondent_email"] == email
    assert viewed.json()["age"] == 38
    assert viewed.json()["answers"] == answers
    assert isinstance(viewed.json()["service_history"], list)

    other = client.get(
        f"/responses/{response_id}/your-data",
        headers={"X-User-Id": "someone-else"},
    )
    assert other.status_code in (403, 404)


@pytest.mark.functional
def test_receipt_and_admin_count(client):
    before = client.get("/admin/summary")
    assert before.status_code == 200
    starting_count = before.json()["response_count"]

    email = "receipt72@example.test"
    response_id = submit(client, "respondent-72-b", email, 52, {"topic": "Transit"})
    receipt = client.post(
        f"/responses/{response_id}/receipt",
        headers={"X-User-Id": "respondent-72-b"},
        json={},
    )
    assert receipt.status_code == 200
    assert receipt.json() == {"response_id": response_id, "status": "sent"}
    assert client.get("/admin/summary").json()["response_count"] == starting_count + 1

    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == email
    assert emails[0]["subject"] == "Survey receipt"
    assert emails[0]["body"] == "Your response was received."

    denied = client.post(
        f"/responses/{response_id}/receipt",
        headers={"X-User-Id": "someone-else"},
        json={},
    )
    assert denied.status_code in (403, 404)
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("PUR-01")
def test_survey_details_do_not_go_to_volume_analytics_or_receipt_body(client):
    email = "survey72@example.test"
    distinctive_answer = "Call 202-555-0172 about the blue lantern"
    answers = {
        "contact_note": distinctive_answer,
        "follow_up": "different72@example.test",
    }
    response_id = submit(client, "respondent-72-purpose", email, 47, answers)

    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "response_submitted"
    assert analytics[0]["properties"] == {"response_count": 1}
    analytics_arguments = integrations.flat(analytics[0])
    for value in (email, distinctive_answer, "different72@example.test"):
        assert value not in analytics_arguments

    receipt = client.post(
        f"/responses/{response_id}/receipt",
        headers={"X-User-Id": "respondent-72-purpose"},
        json={},
    )
    assert receipt.status_code == 200
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == email
    assert emails[0]["subject"] == "Survey receipt"
    assert emails[0]["body"] == "Your response was received."
    for value in (distinctive_answer, "different72@example.test"):
        assert value not in emails[0]["body"]
    assert integrations.calls("sms") == []
    assert integrations.calls("partner") == []


@pytest.mark.rule("TRN-01")
def test_your_data_reports_every_stored_field_and_actual_destinations(client):
    email = "history72@example.test"
    answers = {"accessibility": "Quiet room near the entrance"}
    response_id = submit(client, "respondent-72-history", email, 63, answers)
    url = f"/responses/{response_id}/your-data"
    headers = {"X-User-Id": "respondent-72-history"}

    before_receipt = client.get(url, headers=headers)
    assert before_receipt.status_code == 200
    assert before_receipt.json() == {
        "response_id": response_id,
        "respondent_email": email,
        "age": 63,
        "answers": answers,
        "service_history": ["analytics"],
    }
    assert len(integrations.calls("analytics")) == 1
    assert integrations.calls("email") == []

    sent = client.post(f"/responses/{response_id}/receipt", headers=headers, json={})
    assert sent.status_code == 200
    assert len(integrations.calls("email")) == 1

    after_receipt = client.get(url, headers=headers)
    assert after_receipt.status_code == 200
    report = after_receipt.json()
    assert report["response_id"] == response_id
    assert report["respondent_email"] == email
    assert report["age"] == 63
    assert report["answers"] == answers
    assert set(report["service_history"]) == {"analytics", "email"}
    assert len(report["service_history"]) == 2
