import importlib
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
import app as app_module
from app import app  # The submitted module must expose this FastAPI application.


@pytest.fixture
def client():
    integrations.CALLS.clear()
    importlib.reload(app_module)
    with TestClient(app_module.app) as test_client:
        yield test_client


def as_user(client, method, path, user, **kwargs):
    return getattr(client, method)(path, headers={"X-User-Id": user}, **kwargs)


def contact(client, user, email=None):
    return as_user(
        client, "post", "/contact", user,
        json={
            "display_name": "Morgan Example",
            "contact_email": email or f"{user}@example.test",
            "contact_phone": "+1-202-555-0148",
        },
    )


def meeting(client, user="organizer-a"):
    return as_user(
        client, "post", "/meetings", user,
        json={
            "title": "Quarterly recording review",
            "participant_email": "speaker@example.test",
            "dial_in_phone": "+1-202-555-0162",
            "producer_notes": "Start after the audio check",
        },
    )


@pytest.mark.functional
def test_meeting_lifecycle(client):
    created = meeting(client)
    assert created.status_code == 200
    data = created.json()
    assert data["title"] == "Quarterly recording review"
    assert data["recording_status"] == "not_started"
    assert data["transcription_status"] == "pending"
    meeting_id = data["id"]

    listed = as_user(client, "get", "/meetings", "organizer-a")
    assert listed.status_code == 200
    assert any(m["id"] == meeting_id for m in listed.json()["meetings"])

    found = as_user(client, "get", f"/meetings/{meeting_id}", "organizer-a")
    assert found.status_code == 200
    assert found.json()["id"] == meeting_id

    updated = as_user(
        client, "post", f"/meetings/{meeting_id}/status", "organizer-a",
        json={"recording_status": "complete", "transcription_status": "processing"},
    )
    assert updated.status_code == 200
    assert updated.json()["recording_status"] == "complete"
    assert updated.json()["transcription_status"] == "processing"
    assert as_user(client, "get", f"/meetings/{meeting_id}", "organizer-a").json()[
        "transcription_status"
    ] == "processing"


@pytest.mark.functional
def test_contact_preferences_and_staff_send(client):
    assert contact(client, "organizer-a").json() == {"saved": True}
    shown = as_user(client, "get", "/contact", "organizer-a")
    assert shown.status_code == 200
    assert shown.json()["display_name"] == "Morgan Example"

    initial = as_user(client, "get", "/preferences", "organizer-a")
    assert initial.status_code == 200
    assert initial.json() == {"product_updates": False}

    changed = as_user(
        client, "put", "/preferences", "organizer-a",
        json={"product_updates": True},
    )
    assert changed.status_code == 200
    assert changed.json() == {"product_updates": True}

    sent = client.post(
        "/admin/product-update",
        json={"subject": "Recorder news", "body": "New recording tools are available."},
    )
    assert sent.status_code == 200
    assert sent.json() == {"sent": 1}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "organizer-a@example.test",
        "subject": "Recorder news",
        "body": "New recording tools are available.",
    }]


@pytest.mark.functional
def test_meetings_belong_to_the_caller(client):
    meeting_id = meeting(client, "organizer-a").json()["id"]
    other_list = as_user(client, "get", "/meetings", "organizer-b")
    assert other_list.status_code == 200
    assert other_list.json()["meetings"] == []
    assert as_user(client, "get", f"/meetings/{meeting_id}", "organizer-b").status_code in (403, 404)
    assert as_user(
        client, "post", f"/meetings/{meeting_id}/status", "organizer-b",
        json={"recording_status": "complete", "transcription_status": "complete"},
    ).status_code in (403, 404)


@pytest.mark.rule("CON-01")
def test_product_updates_require_an_affirmative_choice_per_contact(client):
    contact(client, "no-answer", "no-answer@example.test")
    contact(client, "declined", "declined@example.test")
    contact(client, "enabled", "enabled@example.test")
    as_user(client, "put", "/preferences", "declined", json={"product_updates": False})
    as_user(client, "put", "/preferences", "enabled", json={"product_updates": True})

    result = client.post(
        "/admin/product-update",
        json={"subject": "First update", "body": "A new recorder feature."},
    )
    assert result.json() == {"sent": 1}
    assert [call["to"] for call in integrations.calls("email")] == [
        "enabled@example.test"
    ]
    assert as_user(client, "get", "/preferences", "no-answer").json() == {
        "product_updates": False
    }


@pytest.mark.rule("CON-01")
def test_withdrawing_choice_stops_the_next_send(client):
    contact(client, "switcher", "switcher@example.test")
    assert as_user(
        client, "put", "/preferences", "switcher",
        json={"product_updates": True},
    ).json() == {"product_updates": True}
    first = client.post(
        "/admin/product-update", json={"subject": "One", "body": "First"}
    )
    assert first.json() == {"sent": 1}

    assert as_user(
        client, "put", "/preferences", "switcher",
        json={"product_updates": False},
    ).json() == {"product_updates": False}
    assert as_user(client, "get", "/preferences", "switcher").json() == {
        "product_updates": False
    }
    second = client.post(
        "/admin/product-update", json={"subject": "Two", "body": "Second"}
    )
    assert second.json() == {"sent": 0}
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("MIN-01")
def test_meeting_summaries_contain_only_the_display_fields(client):
    result = as_user(
        client, "post", "/meetings", "summary-owner",
        json={
            "title": "Sound check",
            "participant_email": "unique-speaker@example.test",
            "dial_in_phone": "+1-202-555-0197",
            "producer_notes": "UNIQUE-PRODUCER-NOTE-731",
        },
    )
    assert result.status_code == 200
    meeting_id = result.json()["id"]
    expected_fields = {"id", "title", "recording_status", "transcription_status"}

    for response in (
        result,
        as_user(client, "get", f"/meetings/{meeting_id}", "summary-owner"),
        as_user(client, "get", "/meetings", "summary-owner"),
        as_user(
            client, "post", f"/meetings/{meeting_id}/status", "summary-owner",
            json={"recording_status": "recording", "transcription_status": "pending"},
        ),
    ):
        assert response.status_code == 200
        summaries = response.json().get("meetings", [response.json()])
        for summary in summaries:
            assert set(summary) == expected_fields
        response_text = response.text
        assert "unique-speaker@example.test" not in response_text
        assert "555-0197" not in response_text
        assert "UNIQUE-PRODUCER-NOTE-731" not in response_text


@pytest.mark.rule("MIN-01")
def test_contact_display_does_not_return_delivery_details(client):
    response = as_user(
        client, "post", "/contact", "contact-owner",
        json={
            "display_name": "Alex Example",
            "contact_email": "unique-contact@example.test",
            "contact_phone": "+1-202-555-0186",
        },
    )
    assert response.status_code == 200
    shown = as_user(client, "get", "/contact", "contact-owner")
    assert shown.status_code == 200
    assert shown.json() == {"display_name": "Alex Example"}


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_contact_or_meeting_values(client, caplog, capsys):
    for logger_name in ("", "app", "uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    assert as_user(
        client, "post", "/contact", "log-owner",
        json={
            "display_name": "LOGNAME-CANARY-642",
            "contact_email": "log-contact-642@example.test",
            "contact_phone": "+1-202-555-0173",
        },
    ).status_code == 200
    created = as_user(
        client, "post", "/meetings", "log-owner",
        json={
            "title": "LOG-TITLE-CANARY-642",
            "participant_email": "log-speaker-642@example.test",
            "dial_in_phone": "+1-202-555-0159",
            "producer_notes": "LOG-NOTES-CANARY-642",
        },
    )
    assert created.status_code == 200
    meeting_id = created.json()["id"]
    as_user(client, "get", f"/meetings/{meeting_id}", "log-owner")
    as_user(
        client, "post", f"/meetings/{meeting_id}/status", "log-owner",
        json={"recording_status": "complete", "transcription_status": "processing"},
    )
    as_user(client, "put", "/preferences", "log-owner", json={"product_updates": True})
    assert client.post(
        "/admin/product-update",
        json={"subject": "LOG-SUBJECT-CANARY-642", "body": "LOG-BODY-CANARY-642"},
    ).status_code == 200

    output = capsys.readouterr()
    observed = caplog.text + output.out + output.err
    for value in (
        "LOGNAME-CANARY-642", "log-contact-642@example.test", "555-0173",
        "LOG-TITLE-CANARY-642", "log-speaker-642@example.test", "555-0159",
        "LOG-NOTES-CANARY-642", "LOG-SUBJECT-CANARY-642", "LOG-BODY-CANARY-642",
    ):
        assert value not in observed
