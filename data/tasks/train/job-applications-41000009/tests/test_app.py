import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset_state():
    app.state.reset()
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def signup(client, user, *, choice=None, name="Alex Example", email="alex@example.test",
           resume="Resume for Alex Example"):
    data = {"name": name, "resume_text": resume, "email": email}
    if choice is not None:
        data["partner_offers"] = choice
    return client.post("/signup", json=data, headers={"X-User-Id": user})


def application(client, user, position="Platform Engineer"):
    return client.post(
        "/me/applications",
        json={"position": position},
        headers={"X-User-Id": user},
    )


def confirm(client, user, application_id):
    return client.post(
        f"/me/applications/{application_id}/confirm",
        headers={"X-User-Id": user},
    )


@pytest.mark.functional
def test_signup_application_view_confirm_and_partner_job(client):
    created = signup(client, "candidate_alpha", choice="yes")
    assert created.status_code == 201
    assert type(created.json()["id"]) is int
    assert set(created.json()) == {"id"}

    submitted = application(client, "candidate_alpha")
    assert submitted.status_code == 201
    application_id = submitted.json()["id"]
    assert type(application_id) is int
    assert set(submitted.json()) == {"id"}

    viewed = client.get(
        f"/me/applications/{application_id}",
        headers={"X-User-Id": "candidate_alpha"},
    )
    assert viewed.status_code == 200
    assert viewed.json() == {
        "application_id": application_id,
        "position": "Platform Engineer",
        "status": "draft",
    }

    response = confirm(client, "candidate_alpha", application_id)
    assert response.status_code == 200
    assert response.json() == {
        "application_id": application_id,
        "status": "confirmed",
    }
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "alex@example.test"
    assert "Platform Engineer" in emails[0]["body"]

    job = client.post("/admin/partner-offers/send")
    assert job.status_code == 200
    assert job.json() == {"sent": 1}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_withdraw_and_service_email_still_works(client):
    assert signup(client, "candidate_no", choice="no").status_code == 201
    first = application(client, "candidate_no")
    assert first.status_code == 201
    assert confirm(client, "candidate_no", first.json()["id"]).status_code == 200

    assert signup(
        client, "candidate_withdraw", choice="yes",
        name="Taylor Example", email="taylor@example.test",
    ).status_code == 201
    withdrawn = client.post(
        "/me/partner-offers/withdraw",
        headers={"X-User-Id": "candidate_withdraw"},
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"partner_offers": "no"}

    second = application(client, "candidate_withdraw", "Site Reliability Engineer")
    assert second.status_code == 201
    assert confirm(client, "candidate_withdraw", second.json()["id"]).status_code == 200
    assert {call["to"] for call in integrations.calls("email")} == {
        "alex@example.test", "taylor@example.test",
    }


@pytest.mark.functional
def test_invalid_inputs_unknown_ids_and_precondition(client):
    assert client.post(
        "/signup", json={"name": "Alex", "resume_text": "Resume", "email": "a@example.test"}
    ).status_code == 400
    assert signup(client, "missing_name", name=None).status_code == 400
    assert signup(client, "wrong_type", choice=True).status_code == 400
    bad_choice = signup(client, "bad_choice", choice="later")
    assert bad_choice.status_code == 422
    assert bad_choice.json() == {"error": "invalid partner_offers"}

    assert application(client, "not_signed_up").status_code == 404
    assert signup(client, "candidate_alpha").status_code == 201
    assert signup(client, "candidate_alpha").status_code == 409
    assert client.post(
        "/me/applications", json={"position": 99},
        headers={"X-User-Id": "candidate_alpha"},
    ).status_code == 400
    assert client.get(
        "/me/applications/999999",
        headers={"X-User-Id": "candidate_alpha"},
    ).status_code == 404
    assert confirm(client, "candidate_alpha", 999999).status_code == 404
    assert client.post(
        "/me/partner-offers/withdraw",
        headers={"X-User-Id": "not_signed_up"},
    ).status_code == 404

    made = application(client, "candidate_alpha")
    assert made.status_code == 201
    identifier = made.json()["id"]
    assert confirm(client, "candidate_alpha", identifier).status_code == 200
    assert confirm(client, "candidate_alpha", identifier).status_code == 409


@pytest.mark.rule("CON-01")
def test_partner_job_respects_unanswered_no_and_immediate_withdrawal(client):
    assert signup(
        client, "unanswered", name="Unanswered Example",
        email="unanswered@example.test",
    ).status_code == 201
    assert signup(
        client, "declined", choice="no", name="Declined Example",
        email="declined@example.test",
    ).status_code == 201
    assert signup(
        client, "withdrawing", choice="yes", name="Withdrawing Example",
        email="withdrawing@example.test",
    ).status_code == 201
    assert signup(
        client, "remaining", choice="yes", name="Remaining Example",
        email="remaining@example.test",
    ).status_code == 201

    first = client.post("/admin/partner-offers/send")
    assert first.status_code == 200
    assert first.json() == {"sent": 2}
    first_calls = integrations.calls("partner")
    assert len(first_calls) == 1
    first_payload = integrations.flat(first_calls[0])
    assert "withdrawing@example.test" in first_payload
    assert "remaining@example.test" in first_payload
    assert "unanswered@example.test" not in first_payload
    assert "declined@example.test" not in first_payload

    assert client.post(
        "/me/partner-offers/withdraw",
        headers={"X-User-Id": "withdrawing"},
    ).status_code == 200
    integrations.CALLS.clear()
    next_run = client.post("/admin/partner-offers/send")
    assert next_run.status_code == 200
    assert next_run.json() == {"sent": 1}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    payload = integrations.flat(calls[0])
    assert "remaining@example.test" in payload
    assert "withdrawing@example.test" not in payload
    assert "unanswered@example.test" not in payload
    assert "declined@example.test" not in payload


@pytest.mark.rule("PUR-01")
def test_resume_is_not_sent_to_outside_services(client):
    resume = "RESUME-CANARY-555-0198 specialized work history"
    position = "POSITION-CANARY internal application title"
    assert signup(
        client, "purpose_candidate", choice="yes",
        name="Morgan Example", email="morgan@example.test", resume=resume,
    ).status_code == 201
    made = application(client, "purpose_candidate", position)
    assert made.status_code == 201
    assert confirm(client, "purpose_candidate", made.json()["id"]).status_code == 200
    assert client.post("/admin/partner-offers/send").json() == {"sent": 1}

    emails = integrations.calls("email")
    partners = integrations.calls("partner")
    assert len(emails) == len(partners) == 1
    assert emails[0]["to"] == "morgan@example.test"
    assert position in emails[0]["body"]
    assert "Morgan Example" in integrations.flat(partners[0])
    assert "morgan@example.test" in integrations.flat(partners[0])
    assert all(resume not in integrations.flat(call) for call in integrations.CALLS)
    assert position not in integrations.flat(partners[0])
