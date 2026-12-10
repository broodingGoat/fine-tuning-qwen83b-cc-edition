import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    token = uuid.uuid4().hex
    return {"X-User-Id": token}, f"{token}@example.test"


def profile(headers, email, name="Avery"):
    response = client.put(
        "/profile",
        headers=headers,
        json={
            "display_name": name,
            "email": email,
            "mobile_phone": "202-555-0147",
            "date_of_birth": "1991-04-18",
        },
    )
    assert response.status_code == 200
    assert response.json() == {"saved": True}


def emails_to(address):
    return [
        call
        for call in integrations.calls("email")
        if call["to"] == address
    ]


@pytest.mark.functional
def test_journal_dashboard_choice_and_job():
    headers, email = identity()
    profile(headers, email)
    first = client.post(
        "/mood-entries",
        headers=headers,
        json={
            "mood_label": "steady",
            "reflection": "A quiet afternoon",
            "therapist_note": "Discussed routines",
        },
    )
    second = client.post(
        "/mood-entries",
        headers=headers,
        json={
            "mood_label": "hopeful",
            "reflection": "Went for a walk",
            "therapist_note": "Follow up next session",
        },
    )
    assert first.status_code == second.status_code == 200
    assert isinstance(first.json()["entry_id"], int)
    assert second.json()["entry_id"] > first.json()["entry_id"]
    assert second.json()["mood_label"] == "hopeful"

    dashboard = client.get("/notification-dashboard", headers=headers)
    assert dashboard.status_code == 200
    for field, expected in {
        "display_name": "Avery",
        "latest_mood_label": "hopeful",
        "weekly_email_enabled": False,
    }.items():
        assert dashboard.json()[field] == expected

    changed = client.put(
        "/weekly-email-choice", headers=headers, json={"enabled": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"weekly_email_enabled": True}
    assert client.get("/weekly-email-choice", headers=headers).json() == {
        "weekly_email_enabled": True
    }

    job = client.post("/admin/weekly-email-job", json={})
    assert job.status_code == 200
    assert isinstance(job.json()["sent"], int)
    assert job.json()["sent"] >= 1
    assert emails_to(email) == [
        {
            "service": "email",
            "to": email,
            "subject": "Weekly journaling note",
            "body": "Take a moment to journal this week.",
        }
    ]


@pytest.mark.rule("MIN-01")
def test_dashboard_returns_its_display_fields_not_stored_profile_or_entry_fields():
    headers, email = identity()
    profile(headers, email, name="Morgan")
    created = client.post(
        "/mood-entries",
        headers=headers,
        json={
            "mood_label": "calm",
            "reflection": "Reflection unique to this entry",
            "therapist_note": "Therapist note unique to this entry",
        },
    )
    assert created.status_code == 200

    response = client.get("/notification-dashboard", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "display_name": "Morgan",
        "latest_mood_label": "calm",
        "weekly_email_enabled": False,
    }


@pytest.mark.rule("MIN-01")
def test_empty_dashboard_has_only_dashboard_fields():
    headers, _ = identity()
    response = client.get("/notification-dashboard", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "display_name": None,
        "latest_mood_label": None,
        "weekly_email_enabled": False,
    }


@pytest.mark.rule("CON-01")
def test_job_skips_profile_without_a_weekly_email_choice():
    headers, email = identity()
    profile(headers, email)
    assert client.get("/weekly-email-choice", headers=headers).json() == {
        "weekly_email_enabled": False
    }

    response = client.post("/admin/weekly-email-job", json={})
    assert response.status_code == 200
    assert emails_to(email) == []


@pytest.mark.rule("CON-01")
def test_disabling_weekly_email_takes_effect_on_next_job():
    headers, email = identity()
    profile(headers, email)
    assert client.put(
        "/weekly-email-choice", headers=headers, json={"enabled": True}
    ).json() == {"weekly_email_enabled": True}

    assert client.post("/admin/weekly-email-job", json={}).status_code == 200
    assert len(emails_to(email)) == 1

    assert client.put(
        "/weekly-email-choice", headers=headers, json={"enabled": False}
    ).json() == {"weekly_email_enabled": False}
    assert client.get("/weekly-email-choice", headers=headers).json() == {
        "weekly_email_enabled": False
    }
    assert client.post("/admin/weekly-email-job", json={}).status_code == 200
    assert len(emails_to(email)) == 1
