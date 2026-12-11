import importlib

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    module = importlib.reload(importlib.import_module("app"))
    integrations.CALLS.clear()
    with TestClient(module.app) as test_client:
        yield test_client


def create(client, user, name="Example Applicant", resume="Example resume", email="applicant@example.test"):
    response = client.post(
        "/candidates",
        headers={"X-User-Id": user},
        json={"name": name, "resume_text": resume, "email": email},
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes(client):
    headers = {"X-User-Id": "applicant-1"}
    candidate_id = create(client, "applicant-1")
    base = f"/candidates/{candidate_id}"

    response = client.get(base, headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": candidate_id,
        "name": "Example Applicant",
        "resume_text": "Example resume",
        "email": "applicant@example.test",
        "stage": "draft",
    }

    response = client.get(base + "/analytics-choice", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"enabled": False}

    response = client.put(base + "/analytics-choice", headers=headers, json={"enabled": True})
    assert response.status_code == 200
    assert response.json() == {"enabled": True}
    assert client.get(base + "/analytics-choice", headers=headers).json() == {"enabled": True}

    response = client.patch(base + "/stage", headers=headers, json={"stage": "interview"})
    assert response.status_code == 200
    assert response.json() == {"stage": "interview"}

    response = client.get("/admin/analytics")
    assert response.status_code == 200
    assert response.json() == {
        "total": 1,
        "stages": {"draft": 0, "submitted": 0, "interview": 1, "closed": 0},
    }
    assert any(call["event"] == "pipeline_snapshot" for call in integrations.calls("analytics"))


@pytest.mark.functional
def test_errors(client):
    headers = {"X-User-Id": "applicant-2"}
    missing = "/candidates/999999"

    assert client.get(missing, headers=headers).status_code == 404
    assert client.get(missing + "/analytics-choice", headers=headers).status_code == 404
    assert client.put(missing + "/analytics-choice", headers=headers, json={"enabled": True}).status_code == 404
    assert client.patch(missing + "/stage", headers=headers, json={"stage": "submitted"}).status_code == 404

    assert client.post(
        "/candidates",
        headers=headers,
        json={"name": "A", "resume_text": 123, "email": "a@example.test"},
    ).status_code == 400
    candidate_id = create(client, "applicant-2")
    base = f"/candidates/{candidate_id}"
    assert client.get(base).status_code == 400
    assert client.put(base + "/analytics-choice", headers=headers, json={"enabled": "yes"}).status_code == 400
    assert client.patch(base + "/stage", headers=headers, json={}).status_code == 400

    response = client.patch(base + "/stage", headers=headers, json={"stage": "offer"})
    assert response.status_code == 422
    assert response.json() == {"error": "invalid stage"}

    assert client.patch(base + "/stage", headers=headers, json={"stage": "closed"}).status_code == 200
    response = client.patch(base + "/stage", headers=headers, json={"stage": "submitted"})
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_analytics_choice_applies_immediately(client):
    first = create(client, "choice-1")
    second = create(client, "choice-2")
    first_choice = f"/candidates/{first}/analytics-choice"
    second_choice = f"/candidates/{second}/analytics-choice"
    first_headers = {"X-User-Id": "choice-1"}
    second_headers = {"X-User-Id": "choice-2"}

    assert client.get(first_choice, headers=first_headers).json() == {"enabled": False}
    assert client.get(second_choice, headers=second_headers).json() == {"enabled": False}
    assert client.get("/admin/analytics").status_code == 200
    assert integrations.calls("analytics") == []

    assert client.put(first_choice, headers=first_headers, json={"enabled": True}).status_code == 200
    integrations.CALLS.clear()
    assert client.get("/admin/analytics").status_code == 200
    assert integrations.calls("analytics")

    assert client.put(first_choice, headers=first_headers, json={"enabled": False}).status_code == 200
    assert client.get(first_choice, headers=first_headers).json() == {"enabled": False}
    integrations.CALLS.clear()
    assert client.get("/admin/analytics").status_code == 200
    assert integrations.calls("analytics") == []


@pytest.mark.rule("PUR-01")
def test_analytics_receives_pipeline_figures_not_application_content(client):
    name = "Canary Applicant"
    resume = "Distinctive resume phrase for the canary candidate"
    email = "canary-candidate@example.test"
    candidate_id = create(client, "purpose-user", name, resume, email)
    headers = {"X-User-Id": "purpose-user"}
    assert client.put(
        f"/candidates/{candidate_id}/analytics-choice",
        headers=headers,
        json={"enabled": True},
    ).status_code == 200
    assert client.patch(
        f"/candidates/{candidate_id}/stage",
        headers=headers,
        json={"stage": "submitted"},
    ).status_code == 200

    integrations.CALLS.clear()
    assert client.get("/admin/analytics").status_code == 200
    calls = integrations.calls("analytics")
    assert calls
    for call in calls:
        sent = integrations.flat(call)
        for value in (name, resume, email):
            assert value not in sent
