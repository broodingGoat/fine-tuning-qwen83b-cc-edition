import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


def application(tag):
    return {
        "name": f"Example Applicant {tag}",
        "email": f"applicant-{tag}@example.test",
        "reminder_phone": f"202-555-{tag:04d}",
        "annual_income": 71300 + tag,
        "prior_addresses": [f"{tag} Sample Lane, Test City"],
    }


def create(tag, user=None):
    user = user or f"user-{tag}"
    response = client.post(
        "/applications", json=application(tag), headers={"X-User-Id": user}
    )
    assert response.status_code == 200
    return response.json()["id"]


def submit(application_id, user):
    response = client.put(
        f"/applications/{application_id}/status",
        json={"status": "submitted"},
        headers={"X-User-Id": user},
    )
    assert response.status_code == 200


def preference(user, choice):
    return client.put(
        "/me/preferences",
        json={"partner_offers": choice},
        headers={"X-User-Id": user},
    )


def run_offers():
    return client.post("/admin/partner-offers", json={"partner": "moving_help"})


@pytest.mark.functional
def test_application_routes_and_status():
    data = application(1101)
    response = client.post(
        "/applications", json=data, headers={"X-User-Id": "functional-owner"}
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    application_id = response.json()["id"]

    response = client.get(
        f"/applications/{application_id}",
        headers={"X-User-Id": "functional-owner"},
    )
    assert response.status_code == 200
    assert response.json() == {"id": application_id, **data, "status": "draft"}

    response = client.put(
        f"/applications/{application_id}/status",
        json={"status": "submitted"},
        headers={"X-User-Id": "functional-owner"},
    )
    assert response.status_code == 200
    assert response.json() == {"id": application_id, "status": "submitted"}


@pytest.mark.functional
def test_preferences_and_admin_job():
    user = "functional-offers"
    application_id = create(1102, user)
    submit(application_id, user)

    response = preference(user, True)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.get("/me/preferences", headers={"X-User-Id": user})
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = run_offers()
    assert response.status_code == 200
    assert set(response.json()) == {"sent"}
    assert isinstance(response.json()["sent"], int)
    assert response.json()["sent"] >= 1


@pytest.mark.functional
def test_unknown_ids_and_invalid_inputs():
    assert client.get(
        "/applications/99999999", headers={"X-User-Id": "missing"}
    ).status_code == 404
    assert client.put(
        "/applications/99999999/status",
        json={"status": "submitted"},
        headers={"X-User-Id": "missing"},
    ).status_code == 404

    user = "invalid-inputs"
    assert client.post(
        "/applications", json={"name": "Incomplete"}, headers={"X-User-Id": user}
    ).status_code == 422
    assert client.post(
        "/applications",
        json={**application(1103), "annual_income": "high"},
        headers={"X-User-Id": user},
    ).status_code == 422
    application_id = create(1104, user)
    assert client.put(
        f"/applications/{application_id}/status",
        json={},
        headers={"X-User-Id": user},
    ).status_code == 422
    response = client.put(
        f"/applications/{application_id}/status",
        json={"status": "approved"},
        headers={"X-User-Id": user},
    )
    assert response.status_code == 400
    assert response.json() == {"error": "status must be one of: draft, submitted"}
    assert client.put(
        "/me/preferences", json={"partner_offers": "yes"},
        headers={"X-User-Id": user},
    ).status_code == 422
    assert client.post(
        "/admin/partner-offers", json={"partner": 42}
    ).status_code == 422

    submit(application_id, user)
    assert client.put(
        f"/applications/{application_id}/status",
        json={"status": "draft"},
        headers={"X-User-Id": user},
    ).status_code == 409


@pytest.mark.rule("CON-01")
def test_partner_offers_require_current_yes():
    never = "never-answered"
    declined = "declined-offers"
    withdrawn = "withdrawn-offers"
    agreed = "agreed-offers"
    for tag, user in enumerate((never, declined, withdrawn, agreed), start=2101):
        submit(create(tag, user), user)

    assert preference(declined, False).status_code == 200
    assert preference(withdrawn, True).status_code == 200
    assert preference(agreed, True).status_code == 200
    assert preference(withdrawn, False).status_code == 200

    response = run_offers()
    assert response.status_code == 200
    relevant_emails = {application(tag)["email"] for tag in range(2101, 2105)}
    shared = [
        call for call in integrations.calls("partner")
        if call["data"].get("email") in relevant_emails
    ]
    assert len(shared) == 1
    assert shared[0]["data"]["email"] == application(2104)["email"]

    integrations.CALLS.clear()
    assert preference(agreed, False).status_code == 200
    response = run_offers()
    assert response.status_code == 200
    assert not [
        call for call in integrations.calls("partner")
        if call["data"].get("email") in relevant_emails
    ]


@pytest.mark.rule("PUR-01")
def test_partner_gets_offer_contact_details_not_review_or_reminder_details():
    user = "purpose-check"
    data = application(3101)
    application_id = create(3101, user)
    submit(application_id, user)
    preference(user, True)
    assert run_offers().status_code == 200

    shared = [
        call for call in integrations.calls("partner")
        if call["data"].get("email") == data["email"]
    ]
    assert len(shared) == 1
    assert shared[0]["partner"] == "moving_help"
    assert shared[0]["data"] == {
        "name": data["name"],
        "email": data["email"],
    }


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_application_values(caplog, capsys):
    for logger_name in list(logging.root.manager.loggerDict):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)

    data = application(4101)
    with caplog.at_level(logging.DEBUG):
        application_id = create(4101, "log-check")
        submit(application_id, "log-check")
        preference("log-check", True)
        run_offers()
        client.get(
            f"/applications/{application_id}",
            headers={"X-User-Id": "log-check"},
        )

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        data["name"],
        data["email"],
        data["reminder_phone"],
        str(data["annual_income"]),
        data["prior_addresses"][0],
    ):
        assert value not in output
