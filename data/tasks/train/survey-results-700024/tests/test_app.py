import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def submit(user, email, age, answers):
    return client.post(
        "/responses",
        headers={"X-User-Id": user},
        json={"respondent_email": email, "age": age, "answers": answers},
    )


@pytest.mark.functional
def test_submission_and_review():
    email = "review24@example.test"
    answers = {"favorite_format": "online", "comment": "Easy to complete"}
    created = submit("reviewer-24", email, 35, answers)
    assert created.status_code == 200
    response_id = created.json()["response_id"]
    assert created.json()["status"] == "recorded"

    reviewed = client.get(
        f"/responses/{response_id}", headers={"X-User-Id": "reviewer-24"}
    )
    assert reviewed.status_code == 200
    assert reviewed.json() == {
        "response_id": response_id,
        "respondent_email": email,
        "age": 35,
        "answers": answers,
    }
    assert any(
        call["to"] == email
        and call["subject"] == "Survey received"
        and call["body"] == f"Response {response_id} received."
        for call in integrations.calls("email")
    )


@pytest.mark.functional
def test_aggregate_counts():
    before = client.get("/admin/aggregate")
    assert before.status_code == 200
    baseline = before.json()

    assert submit(
        "aggregate-24-a", "aggregate-a@example.test", 24,
        {"favorite_format": "paper"},
    ).status_code == 200
    assert submit(
        "aggregate-24-b", "aggregate-b@example.test", 52,
        {"favorite_format": "paper", "comment": "Fine"},
    ).status_code == 200
    assert submit(
        "aggregate-24-c", "aggregate-c@example.test", 40, {}
    ).status_code == 200

    result = client.get("/admin/aggregate")
    assert result.status_code == 200
    data = result.json()
    assert data["total"] == baseline["total"] + 3
    for key, increment in {"paper": 2, "unanswered": 1}.items():
        assert data["formats"][key] == baseline["formats"].get(key, 0) + increment
    for key in ("under_30", "30_49", "50_plus"):
        assert data["age_groups"][key] == baseline["age_groups"].get(key, 0) + 1


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_task_fields():
    email = "purpose24@example.test"
    distinctive_answer = "purple-origami-24"
    result = submit(
        "purpose-24", email, 67,
        {"favorite_format": "online", "comment": distinctive_answer},
    )
    assert result.status_code == 200
    response_id = result.json()["response_id"]

    analytics = [
        call for call in integrations.calls("analytics")
        if call.get("properties", {}).get("response_id") == response_id
    ]
    assert len(analytics) == 1
    assert analytics[0]["event"] == "response_submitted"
    assert analytics[0]["properties"]["answer_count"] == 2
    analytics_text = repr(analytics[0])
    assert email not in analytics_text
    assert distinctive_answer not in analytics_text
    assert "'age': 67" not in analytics_text

    receipts = [
        call for call in integrations.calls("email") if call["to"] == email
    ]
    assert len(receipts) == 1
    assert distinctive_answer not in repr(receipts[0])
    assert "'age': 67" not in repr(receipts[0])


@pytest.mark.rule("TRN-01")
def test_my_data_includes_every_response_and_delivery():
    user = "transparency-24"
    first = submit(
        user, "transparency-a@example.test", 28,
        {"favorite_format": "online", "comment": "First answer"},
    )
    second = submit(
        user, "transparency-b@example.test", 51,
        {"favorite_format": "paper", "comment": "Second answer"},
    )
    assert first.status_code == second.status_code == 200
    ids = {first.json()["response_id"], second.json()["response_id"]}

    result = client.get("/me/data", headers={"X-User-Id": user})
    assert result.status_code == 200
    data = result.json()
    responses = {item["response_id"]: item for item in data["responses"]}
    assert ids <= responses.keys()
    assert {
        (responses[item]["respondent_email"], responses[item]["age"])
        for item in ids
    } == {
        ("transparency-a@example.test", 28),
        ("transparency-b@example.test", 51),
    }
    assert responses[first.json()["response_id"]]["answers"]["comment"] == "First answer"
    assert responses[second.json()["response_id"]]["answers"]["comment"] == "Second answer"

    transmissions = data["transmissions"]
    for response_id in ids:
        relevant = [item for item in transmissions if item["response_id"] == response_id]
        assert {item["service"] for item in relevant} >= {"email", "analytics"}
        email_entry = next(item for item in relevant if item["service"] == "email")
        analytics_entry = next(
            item for item in relevant if item["service"] == "analytics"
        )
        assert {"respondent_email", "response_id"} <= set(email_entry["fields"])
        assert {"response_id", "answer_count"} <= set(analytics_entry["fields"])

    assert len(integrations.calls("email")) == 2
    assert len(integrations.calls("analytics")) == 2
