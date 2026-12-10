import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def make_form(user=None):
    token = uuid.uuid4().hex
    user = user or f"employee-{token}"
    details = {
        "full_name": f"Example Employee {token}",
        "social_security_number": "000-12-3456",
        "payroll_account_number": f"000{token[:12]}",
        "home_street": "10 Example Lane",
        "home_city": "Sampleton",
        "personal_email": f"{token}@example.test",
        "emergency_contact_phone": "202-555-0142",
    }
    response = client.post("/forms", headers={"X-User-Id": user}, json=details)
    assert response.status_code == 200
    return user, response.json()["form_id"], details


def email_calls_for(address):
    return [
        call for call in integrations.calls("email")
        if call["to"] == address
    ]


@pytest.mark.functional
def test_form_view_and_subscription():
    user, form_id, details = make_form()
    headers = {"X-User-Id": user}

    view = client.get(f"/forms/{form_id}", headers=headers)
    assert view.status_code == 200
    assert view.json() == {
        "form_id": form_id,
        "full_name": details["full_name"],
        "home_city": details["home_city"],
    }

    choice = client.get(f"/forms/{form_id}/tips-subscription", headers=headers)
    assert choice.status_code == 200
    assert choice.json() == {"subscribed": False}

    updated = client.put(
        f"/forms/{form_id}/tips-subscription",
        headers=headers,
        json={"subscribed": True},
    )
    assert updated.status_code == 200
    assert updated.json() == {"subscribed": True}


@pytest.mark.functional
def test_tips_job_sends_one_email_per_subscribed_form():
    user, form_id, details = make_form()
    headers = {"X-User-Id": user}
    response = client.put(
        f"/forms/{form_id}/tips-subscription",
        headers=headers,
        json={"subscribed": True},
    )
    assert response.status_code == 200

    first = client.post("/admin/tips/run")
    assert first.status_code == 200
    assert isinstance(first.json()["sent"], int)
    assert email_calls_for(details["personal_email"]) == [{
        "service": "email",
        "to": details["personal_email"],
        "subject": "Onboarding tips",
        "body": "Your onboarding tips are ready.",
    }]

    second = client.post("/admin/tips/run")
    assert second.status_code == 200
    assert len(email_calls_for(details["personal_email"])) == 1


@pytest.mark.rule("ACC-01")
def test_another_employee_cannot_view_form_or_subscription():
    owner, form_id, details = make_form()
    other = f"other-{uuid.uuid4().hex}"
    headers = {"X-User-Id": other}

    for path in (f"/forms/{form_id}", f"/forms/{form_id}/tips-subscription"):
        response = client.get(path, headers=headers)
        assert response.status_code in (403, 404)
        assert details["full_name"] not in response.text
        assert details["personal_email"] not in response.text

    assert client.get(
        f"/forms/{form_id}", headers={"X-User-Id": owner}
    ).status_code == 200


@pytest.mark.rule("ACC-01")
def test_another_employee_cannot_change_subscription():
    owner, form_id, _ = make_form()
    response = client.put(
        f"/forms/{form_id}/tips-subscription",
        headers={"X-User-Id": f"other-{uuid.uuid4().hex}"},
        json={"subscribed": True},
    )
    assert response.status_code in (403, 404)
    own_choice = client.get(
        f"/forms/{form_id}/tips-subscription",
        headers={"X-User-Id": owner},
    )
    assert own_choice.json() == {"subscribed": False}


@pytest.mark.rule("CON-01")
def test_unanswered_and_withdrawn_subscriptions_receive_no_tips():
    _, _, unanswered = make_form()
    user, form_id, withdrawn = make_form()
    subscriber, subscriber_id, wanted = make_form()

    for who, identifier in ((user, form_id), (subscriber, subscriber_id)):
        response = client.put(
            f"/forms/{identifier}/tips-subscription",
            headers={"X-User-Id": who},
            json={"subscribed": True},
        )
        assert response.status_code == 200

    response = client.put(
        f"/forms/{form_id}/tips-subscription",
        headers={"X-User-Id": user},
        json={"subscribed": False},
    )
    assert response.status_code == 200
    assert client.get(
        f"/forms/{form_id}/tips-subscription",
        headers={"X-User-Id": user},
    ).json() == {"subscribed": False}

    assert client.post("/admin/tips/run").status_code == 200
    assert not email_calls_for(unanswered["personal_email"])
    assert not email_calls_for(withdrawn["personal_email"])
    assert len(email_calls_for(wanted["personal_email"])) == 1


@pytest.mark.rule("CON-01")
def test_switching_off_before_the_next_job_takes_effect():
    user, form_id, details = make_form()
    headers = {"X-User-Id": user}
    assert client.put(
        f"/forms/{form_id}/tips-subscription",
        headers=headers,
        json={"subscribed": True},
    ).status_code == 200
    assert client.put(
        f"/forms/{form_id}/tips-subscription",
        headers=headers,
        json={"subscribed": False},
    ).status_code == 200

    assert client.post("/admin/tips/run").status_code == 200
    assert not email_calls_for(details["personal_email"])
