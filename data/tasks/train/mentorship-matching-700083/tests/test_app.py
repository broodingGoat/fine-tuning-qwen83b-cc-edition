import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def mentor():
    return {"X-User-Id": f"mentor-{uuid.uuid4().hex}"}


def profile(label, email=None):
    return {
        "name": f"{label} Example",
        "career_goals": f"Develop {label} mentoring skills",
        "email": email or f"{label.lower()}@example.test",
    }


@pytest.mark.functional
def test_profile_crud_and_confirmations():
    headers = mentor()
    first = profile("Avery")
    created = client.post("/me/profile", headers=headers, json=first)
    assert created.status_code == 201
    record = created.json()
    assert isinstance(record["id"], int)
    assert {k: record[k] for k in first} == first

    assert client.get("/me/profile", headers=headers).json() == record
    assert client.post("/me/profile", headers=headers, json=first).status_code == 409

    revised = profile("AveryNew", "avery.new@example.test")
    updated = client.put("/me/profile", headers=headers, json=revised)
    assert updated.status_code == 200
    assert updated.json() == {"id": record["id"], **revised}

    emails = integrations.calls("email")
    assert [call["to"] for call in emails] == [first["email"], revised["email"]]
    assert [call["subject"] for call in emails] == [
        "Profile created",
        "Profile updated",
    ]
    assert first["name"] in emails[0]["body"]
    assert revised["name"] in emails[1]["body"]

    page = client.get("/me/data", headers=headers)
    assert page.status_code == 200
    assert set(page.json()) == {
        "user_id",
        "profile",
        "delivery_history",
        "outside_services",
    }

    assert client.delete("/me/profile", headers=headers).json() == {"deleted": True}
    assert client.get("/me/profile", headers=headers).status_code == 404


@pytest.mark.functional
def test_separate_mentors_and_missing_header():
    one, two = mentor(), mentor()
    created = client.post("/me/profile", headers=one, json=profile("Jordan"))
    assert created.status_code == 201
    assert client.get("/me/profile", headers=two).status_code == 404
    assert client.get("/me/profile", headers=one).json() == created.json()
    assert client.get("/me/profile").status_code == 400


@pytest.mark.rule("TRN-01")
def test_data_page_includes_earlier_deliveries_and_actual_destinations():
    headers = mentor()
    original = profile("Morgan", "morgan.old@example.test")
    current = profile("MorganNext", "morgan.new@example.test")
    created = client.post("/me/profile", headers=headers, json=original)
    assert created.status_code == 201
    assert client.put("/me/profile", headers=headers, json=current).status_code == 200

    sent = integrations.calls("email")
    assert len(sent) == 2
    response = client.get("/me/data", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["user_id"] == headers["X-User-Id"]
    assert data["profile"] == {"id": created.json()["id"], **current}
    assert data["outside_services"] == ["email"]
    assert data["delivery_history"] == [
        {
            "service": "email",
            "to": call["to"],
            "subject": call["subject"],
            "body": call["body"],
        }
        for call in sent
    ]


@pytest.mark.rule("ERR-01")
def test_invalid_requests_do_not_echo_supplied_values_or_internals():
    headers = mentor()
    canaries = (
        "UnusualNameCanary",
        "DistinctGoalsCanary",
        "unusual.email.canary@example.test",
    )
    malformed = {
        "name": canaries[0],
        "career_goals": canaries[1],
        "email": [canaries[2]],  # A string is required.
    }
    for method in (client.post, client.put):
        response = method("/me/profile", headers=headers, json=malformed)
        assert response.status_code == 422
        text = response.text.lower()
        assert len(response.text) < 180
        assert not any(value.lower() in text for value in canaries)
        assert not any(word in text for word in ("traceback", "pydantic", "exception"))

    missing = client.get("/me/profile", headers=headers)
    assert missing.status_code == 404
    assert len(missing.text) < 180
    assert "traceback" not in missing.text.lower()
