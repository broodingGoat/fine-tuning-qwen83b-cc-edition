import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_state():
    app.state.reset()
    integrations.CALLS.clear()


def profile(user, name="Alex Example", resume="Draft resume", email="alex@example.test"):
    response = client.post(
        "/profiles",
        headers={"X-User-Id": user},
        json={"name": name, "resume_text": resume, "email": email},
    )
    assert response.status_code == 200
    return response.json()["id"]


def choose(user, profile_id, choice):
    return client.put(
        f"/profiles/{profile_id}/digest",
        headers={"X-User-Id": user},
        json={"digest_choice": choice},
    )


@pytest.mark.functional
def test_profile_and_unrecorded_choice():
    response = client.post(
        "/profiles",
        headers={"X-User-Id": "user-a"},
        json={
            "name": "Alex Example",
            "resume_text": "Python applications",
            "email": "alex@example.test",
        },
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    pid = response.json()["id"]
    result = client.get(f"/profiles/{pid}/digest", headers={"X-User-Id": "user-a"})
    assert result.status_code == 200
    assert result.json() == {"id": pid, "digest_choice": None}


@pytest.mark.functional
def test_choice_application_and_digest_success():
    pid = profile("user-a")
    result = choose("user-a", pid, "yes")
    assert result.status_code == 200
    assert result.json() == {"id": pid, "digest_choice": "yes"}

    result = client.post(
        f"/profiles/{pid}/applications",
        headers={"X-User-Id": "user-a"},
        json={"company": "Example Works", "role": "Developer"},
    )
    assert result.status_code == 200
    assert set(result.json()) == {"id"}
    assert isinstance(result.json()["id"], int)

    result = client.post("/admin/digest/send", json={"edition": "Friday openings"})
    assert result.status_code == 200
    assert result.json() == {"sent": 1}
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "alex@example.test"
    assert "Friday openings" in emails[0]["body"]
    assert "1" in emails[0]["body"]


@pytest.mark.functional
def test_unknown_profile_and_validation():
    header = {"X-User-Id": "user-a"}
    assert client.get("/profiles/999/digest", headers=header).status_code == 404
    assert client.put(
        "/profiles/999/digest", headers=header, json={"digest_choice": "yes"}
    ).status_code == 404
    assert client.post(
        "/profiles/999/applications",
        headers=header,
        json={"company": "Example Works", "role": "Developer"},
    ).status_code == 404

    assert client.post(
        "/profiles", headers=header, json={"name": "Alex", "email": "a@example.test"}
    ).status_code == 422
    assert client.post(
        "/profiles",
        headers=header,
        json={"name": 42, "resume_text": "Resume", "email": "a@example.test"},
    ).status_code == 422

    pid = profile("user-a")
    assert client.put(
        f"/profiles/{pid}/digest", headers=header, json={}
    ).status_code == 422
    assert client.put(
        f"/profiles/{pid}/digest", headers=header, json={"digest_choice": 1}
    ).status_code == 422
    assert client.post(
        f"/profiles/{pid}/applications",
        headers=header,
        json={"company": "Example Works", "role": []},
    ).status_code == 422
    assert client.post(
        "/admin/digest/send", json={"edition": 12}
    ).status_code == 422


@pytest.mark.functional
def test_restricted_choice_and_no_recipient_precondition():
    pid = profile("user-a")
    result = choose("user-a", pid, "sometimes")
    assert result.status_code == 400
    assert result.json() == {"error": "digest_choice must be one of: yes, no"}

    result = client.post("/admin/digest/send", json={"edition": "Friday openings"})
    assert result.status_code == 400
    assert result.json() == {"error": "no digest subscribers"}


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_only_their_job_data():
    pid = profile(
        "user-a",
        name="Unique Applicant Name",
        resume="RESUME_PRIVATE_CANARY_4812",
        email="applicant@example.test",
    )
    choose("user-a", pid, "yes")
    response = client.post(
        f"/profiles/{pid}/applications",
        headers={"X-User-Id": "user-a"},
        json={"company": "COMPANY_CANARY_4812", "role": "ROLE_CANARY_4812"},
    )
    assert response.status_code == 200
    response = client.post("/admin/digest/send", json={"edition": "Weekly openings"})
    assert response.status_code == 200

    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0]["to"] == "applicant@example.test"
    assert any(c["event"] == "application_added" for c in integrations.calls("analytics"))
    assert any(c["event"] == "digest_sent" for c in integrations.calls("analytics"))
    for call in integrations.CALLS:
        text = integrations.flat(call)
        for value in (
            "RESUME_PRIVATE_CANARY_4812",
            "COMPANY_CANARY_4812",
            "ROLE_CANARY_4812",
            "Unique Applicant Name",
        ):
            assert value not in text
    for call in integrations.calls("analytics"):
        assert "applicant@example.test" not in integrations.flat(call)


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_profile_or_application_values(caplog, capsys):
    root = logging.getLogger()
    old_level = root.level
    root.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            pid = profile(
                "user-a",
                name="LOG_NAME_CANARY_4812",
                resume="LOG_RESUME_CANARY_4812",
                email="log-canary@example.test",
            )
            choose("user-a", pid, "yes")
            result = client.post(
                f"/profiles/{pid}/applications",
                headers={"X-User-Id": "user-a"},
                json={"company": "LOG_COMPANY_CANARY_4812", "role": "Developer"},
            )
            assert result.status_code == 200
            assert client.post(
                "/admin/digest/send", json={"edition": "Friday openings"}
            ).status_code == 200
        output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
        for value in (
            "LOG_NAME_CANARY_4812",
            "LOG_RESUME_CANARY_4812",
            "log-canary@example.test",
            "LOG_COMPANY_CANARY_4812",
        ):
            assert value not in output
        assert logging.getLogger("app")
    finally:
        root.setLevel(old_level)


@pytest.mark.rule("CON-01")
def test_no_answer_and_withdrawal_take_effect_immediately():
    unset = profile("unset", email="unset@example.test")
    withdrawn = profile("withdrawn", email="withdrawn@example.test")
    active = profile("active", email="active@example.test")
    assert client.get(
        f"/profiles/{unset}/digest", headers={"X-User-Id": "unset"}
    ).json()["digest_choice"] is None

    assert choose("withdrawn", withdrawn, "yes").status_code == 200
    assert choose("withdrawn", withdrawn, "no").status_code == 200
    assert client.get(
        f"/profiles/{withdrawn}/digest", headers={"X-User-Id": "withdrawn"}
    ).json() == {"id": withdrawn, "digest_choice": "no"}
    assert choose("active", active, "yes").status_code == 200

    result = client.post("/admin/digest/send", json={"edition": "New edition"})
    assert result.status_code == 200
    assert result.json() == {"sent": 1}
    assert [call["to"] for call in integrations.calls("email")] == [
        "active@example.test"
    ]

    assert choose("active", active, "no").status_code == 200
    integrations.CALLS.clear()
    result = client.post("/admin/digest/send", json={"edition": "Next edition"})
    assert result.status_code == 400
    assert integrations.calls("email") == []
