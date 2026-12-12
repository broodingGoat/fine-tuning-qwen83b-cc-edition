import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def member(client, *, newsletter=None):
    token = uuid.uuid4().hex
    header = {"X-User-Id": f"mentor-{token}"}
    details = {
        "name": f"Member {token}",
        "career_goals": f"Explore mentoring {token}",
        "email": f"{token}@example.test",
    }
    if newsletter is not None:
        details["newsletter"] = newsletter
    response = client.post("/signup", headers=header, json=details)
    assert response.status_code == 200
    return header, details, response.json()["id"]


@pytest.mark.functional
def test_route_successes_and_service_receipt_after_no_and_withdrawal(client):
    no_header, no_details, _ = member(client, newsletter=False)
    withdrawn_header, withdrawn_details, _ = member(client, newsletter=True)

    preference = client.put(
        "/me/preferences", headers=withdrawn_header, json={"newsletter": False}
    )
    assert preference.status_code == 200
    assert preference.json() == {"newsletter": False}

    for header, details, session_format in (
        (no_header, no_details, "video"),
        (withdrawn_header, withdrawn_details, "phone"),
    ):
        created = client.post(
            "/me/match-requests",
            headers=header,
            json={"session_format": session_format},
        )
        assert created.status_code == 200
        request_id = created.json()["id"]
        assert created.json() == {"id": request_id, "status": "requested"}

        fetched = client.get(f"/me/match-requests/{request_id}", headers=header)
        assert fetched.status_code == 200
        assert fetched.json() == {
            "id": request_id,
            "session_format": session_format,
            "status": "requested",
        }
        assert any(
            call["to"] == details["email"]
            for call in integrations.calls("email")
        )

    report = client.post("/admin/newsletter-report", json={})
    assert report.status_code == 200
    assert set(report.json()) == {"reported"}
    assert type(report.json()["reported"]) is int


@pytest.mark.functional
def test_validation_unknown_id_and_open_request_precondition(client):
    token = uuid.uuid4().hex
    header = {"X-User-Id": f"mentor-{token}"}

    assert client.post("/signup", headers=header, json={"name": "Incomplete"}).status_code == 400
    assert client.post(
        "/signup",
        headers=header,
        json={"name": "A", "career_goals": "B", "email": "a@example.test", "newsletter": "yes"},
    ).status_code == 400
    assert client.put(
        "/me/preferences", headers=header, json={"newsletter": False}
    ).status_code == 404

    member_body = {"name": "A", "career_goals": "B", "email": "a@example.test"}
    assert client.post("/signup", headers=header, json=member_body).status_code == 200
    assert client.post("/signup", headers=header, json=member_body).status_code == 409
    assert client.put(
        "/me/preferences", headers=header, json={"newsletter": "no"}
    ).status_code == 400
    assert client.post(
        "/me/match-requests", headers=header, json={}
    ).status_code == 400

    invalid = client.post(
        "/me/match-requests", headers=header, json={"session_format": "in person"}
    )
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "session_format must be one of: video, phone"}

    assert client.get(
        "/me/match-requests/not-a-number", headers=header
    ).status_code == 400
    assert client.get(
        "/me/match-requests/999999999", headers=header
    ).status_code == 404

    first = client.post(
        "/me/match-requests", headers=header, json={"session_format": "video"}
    )
    assert first.status_code == 200
    assert client.post(
        "/me/match-requests", headers=header, json={"session_format": "phone"}
    ).status_code == 409
    assert client.post("/admin/newsletter-report", json=[]).status_code == 400


@pytest.mark.rule("CON-01")
def test_newsletter_job_requires_yes_and_honors_immediate_withdrawal(client):
    unanswered, _, unanswered_id = member(client)
    declined, _, declined_id = member(client, newsletter=False)
    withdrawing, _, withdrawing_id = member(client, newsletter=True)
    continuing, _, continuing_id = member(client, newsletter=True)

    def reported_ids():
        return {
            call.get("properties", {}).get("person_id")
            for call in integrations.calls("analytics")
            if isinstance(call.get("properties"), dict)
        }

    assert client.post("/admin/newsletter-report", json={}).status_code == 200
    ids = reported_ids()
    assert withdrawing_id in ids
    assert continuing_id in ids
    assert unanswered_id not in ids
    assert declined_id not in ids

    changed = client.put(
        "/me/preferences", headers=withdrawing, json={"newsletter": False}
    )
    assert changed.status_code == 200
    integrations.CALLS.clear()

    assert client.post("/admin/newsletter-report", json={}).status_code == 200
    ids = reported_ids()
    assert continuing_id in ids
    assert withdrawing_id not in ids
    assert unanswered_id not in ids
    assert declined_id not in ids


@pytest.mark.rule("PUR-01")
def test_analytics_receives_signup_id_not_matching_details(client):
    token = uuid.uuid4().hex
    header = {"X-User-Id": f"mentor-{token}"}
    details = {
        "name": f"Distinct Name {token}",
        "career_goals": f"Distinct career ambition {token}",
        "email": f"distinct-{token}@example.test",
        "newsletter": True,
    }
    signup = client.post("/signup", headers=header, json=details)
    assert signup.status_code == 200
    signup_id = signup.json()["id"]

    assert client.post("/admin/newsletter-report", json={}).status_code == 200
    analytics = integrations.calls("analytics")
    assert any(
        isinstance(call.get("properties"), dict)
        and call["properties"].get("person_id") == signup_id
        for call in analytics
    )
    for call in analytics:
        transmitted = integrations.flat(call)
        for value in (details["name"], details["career_goals"], details["email"]):
            assert value not in transmitted
