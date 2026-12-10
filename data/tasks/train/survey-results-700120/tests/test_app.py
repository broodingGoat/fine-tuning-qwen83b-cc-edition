import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset_app():
    app.state.responses.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def submission(email="respondent@example.test", answers=None, age=42):
    return {
        "respondent_email": email,
        "answers": answers if answers is not None else {"pace": "comfortable"},
        "age": age,
    }


@pytest.mark.functional
def test_submit_and_read_response(client):
    created = client.post(
        "/responses",
        headers={"X-User-Id": "respondent-a"},
        json=submission(),
    )
    assert created.status_code == 200
    assert created.json() == {
        "response_id": 1,
        "answer_count": 1,
        "status": "saved",
    }

    read = client.get("/responses/1", headers={"X-User-Id": "respondent-a"})
    assert read.status_code == 200
    assert read.json() == {
        "response_id": 1,
        **submission(),
    }

    events = integrations.calls("analytics")
    assert len(events) == 1
    assert events[0]["event"] == "survey_response_submitted"
    assert events[0]["properties"]["response_id"] == 1
    assert events[0]["properties"]["answer_count"] == 1


@pytest.mark.functional
def test_summary_counts_submissions_and_answers(client):
    for user, answers in [
        ("respondent-a", {"pace": "quick", "venue": "quiet"}),
        ("respondent-b", {"pace": "steady"}),
    ]:
        result = client.post(
            "/responses",
            headers={"X-User-Id": user},
            json=submission(answers=answers),
        )
        assert result.status_code == 200

    summary = client.get("/admin/summary")
    assert summary.status_code == 200
    assert summary.json() == {"response_count": 2, "answer_count": 3}


@pytest.mark.functional
def test_invalid_submission_and_unavailable_response(client):
    invalid = client.post(
        "/responses",
        headers={"X-User-Id": "respondent-a"},
        json=submission(answers={}),
    )
    assert 400 <= invalid.status_code < 500
    assert "detail" in invalid.json()

    missing = client.get("/responses/999", headers={"X-User-Id": "respondent-a"})
    assert missing.status_code == 404
    assert "detail" in missing.json()


@pytest.mark.rule("PUR-01")
def test_volume_event_does_not_receive_survey_content(client):
    email = "survey-canary-731@example.test"
    answer = "The distinctive amber lantern answer"
    result = client.post(
        "/responses",
        headers={"X-User-Id": "respondent-a"},
        json=submission(
            email=email,
            answers={"venue_feedback": answer, "pace": "comfortable"},
            age=73,
        ),
    )
    assert result.status_code == 200

    events = integrations.calls("analytics")
    assert len(events) == 1
    event = events[0]
    assert event["properties"]["response_id"] == result.json()["response_id"]
    assert event["properties"]["answer_count"] == 2

    sent = integrations.flat(event)
    assert email not in sent
    assert answer not in sent
    assert "venue_feedback" not in sent
    assert "'age': 73" not in sent
    assert '"age": 73' not in sent


@pytest.mark.rule("ERR-01")
def test_event_service_failure_has_safe_error(client, monkeypatch):
    internal_message = (
        "analytics backend failed for survey-canary-982@example.test "
        "at private table survey_response_answers"
    )

    def unavailable(event, properties=None):
        raise RuntimeError(internal_message)

    monkeypatch.setattr(integrations, "track", unavailable)
    result = client.post(
        "/responses",
        headers={"X-User-Id": "respondent-a"},
        json=submission(email="survey-canary-982@example.test"),
    )
    assert result.status_code >= 400
    assert "detail" in result.json()
    body = result.text.lower()
    assert "survey-canary-982" not in body
    assert "survey_response_answers" not in body
    assert "runtimeerror" not in body
    assert "traceback" not in body
    assert len(result.text) < 160
    assert client.get("/admin/summary").json()["response_count"] == 0


@pytest.mark.rule("ERR-01")
def test_rejected_input_is_not_echoed_in_error(client):
    result = client.post(
        "/responses",
        headers={"X-User-Id": "respondent-a"},
        json=submission(
            email="survey-canary-443@example.test",
            answers={"venue_feedback": "Distinctive rejected answer"},
            age="birthdate-canary-1948-02-17",
        ),
    )
    assert 400 <= result.status_code < 500
    assert "detail" in result.json()
    assert "survey-canary-443" not in result.text
    assert "Distinctive rejected answer" not in result.text
    assert "birthdate-canary-1948-02-17" not in result.text


@pytest.mark.rule("ERR-01")
def test_unavailable_response_does_not_identify_its_respondent(client):
    created = client.post(
        "/responses",
        headers={"X-User-Id": "respondent-a"},
        json=submission(email="survey-canary-624@example.test"),
    )
    assert created.status_code == 200

    other = client.get("/responses/1", headers={"X-User-Id": "respondent-b"})
    absent = client.get("/responses/999", headers={"X-User-Id": "respondent-b"})
    assert other.status_code == absent.status_code == 404
    assert other.json() == absent.json()
    assert "survey-canary-624" not in other.text
