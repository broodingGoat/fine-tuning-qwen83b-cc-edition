import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def unique():
    return uuid.uuid4().hex


def contact(user, company, *, choice=None, email=None):
    suffix = unique()
    body = {
        "name": f"Example Contact {suffix}",
        "email": email or f"contact-{suffix}@example.test",
        "phone": "202-555-0146",
        "company": company,
    }
    if choice is not None:
        body["analytics_opt_in"] = choice
    response = client.post("/contacts", json=body, headers={"X-User-Id": user})
    assert response.status_code == 200, response.text
    return response.json(), body


def rollup(company):
    response = client.post("/admin/analytics/rollup", json={"company": company})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_contact_and_choice_routes():
    user = f"staff-{unique()}"
    company = f"Example Works {unique()}"
    saved, submitted = contact(user, company, choice=True)
    assert saved["id"] > 0
    assert {k: saved[k] for k in submitted} == submitted

    headers = {"X-User-Id": user}
    response = client.get(f"/contacts/{saved['id']}", headers=headers)
    assert response.status_code == 200
    assert response.json() == saved

    response = client.get(
        f"/contacts/{saved['id']}/analytics-choice", headers=headers
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": saved["id"],
        "analytics_opt_in": True,
    }

    response = client.put(
        f"/contacts/{saved['id']}/analytics-choice",
        json={"analytics_opt_in": False},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": saved["id"],
        "analytics_opt_in": False,
    }


@pytest.mark.functional
def test_company_rollup_with_opted_in_contacts():
    company = f"Example Studio {unique()}"
    user = f"staff-{unique()}"
    contact(user, company, choice=True)
    contact(user, company, choice=True)

    assert rollup(company) == {
        "company": company,
        "contact_count": 2,
        "opted_in_count": 2,
    }
    calls = integrations.calls("analytics")
    assert len(calls) == 1
    assert calls[0]["event"] == "crm_opted_in_contact_count"
    assert calls[0]["properties"] == {"contact_count": 2}


@pytest.mark.rule("ERR-01")
def test_duplicate_error_does_not_echo_contact_details():
    user = f"staff-{unique()}"
    company = f"Example Firm {unique()}"
    email = f"duplicate-{unique()}@example.test"
    _, submitted = contact(user, company, email=email)

    response = client.post(
        "/contacts", json=submitted, headers={"X-User-Id": user}
    )
    assert response.status_code == 409
    text = response.text.lower()
    for value in (email, submitted["phone"], submitted["name"], company):
        assert value.lower() not in text
    assert "traceback" not in text
    assert "sqlite" not in text


@pytest.mark.rule("ERR-01")
def test_invalid_request_error_does_not_echo_submitted_values():
    marker = f"invalid-{unique()}@example.test"
    response = client.post(
        "/contacts",
        headers={"X-User-Id": f"staff-{unique()}"},
        json={
            "name": [marker],
            "email": marker,
            "phone": "202-555-0198",
            "company": "Example Invalid Company",
        },
    )
    assert 400 <= response.status_code < 500
    text = response.text.lower()
    assert marker.lower() not in text
    assert "202-555-0198" not in text
    assert "traceback" not in text


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_enter_optional_analytics():
    company = f"Example Office {unique()}"
    user = f"staff-{unique()}"
    unchosen, _ = contact(user, company)
    declined, _ = contact(user, company, choice=False)

    for saved in (unchosen, declined):
        response = client.get(
            f"/contacts/{saved['id']}/analytics-choice",
            headers={"X-User-Id": user},
        )
        assert response.status_code == 200
        assert response.json()["analytics_opt_in"] is False

    assert rollup(company) == {
        "company": company,
        "contact_count": 2,
        "opted_in_count": 0,
    }
    assert integrations.calls("analytics") == []


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_rollup_and_can_be_reversed():
    company = f"Example Partners {unique()}"
    user = f"staff-{unique()}"
    saved, _ = contact(user, company, choice=True)
    path = f"/contacts/{saved['id']}/analytics-choice"
    headers = {"X-User-Id": user}

    assert rollup(company)["opted_in_count"] == 1
    assert len(integrations.calls("analytics")) == 1

    response = client.put(path, json={"analytics_opt_in": False}, headers=headers)
    assert response.status_code == 200
    assert client.get(path, headers=headers).json()["analytics_opt_in"] is False
    integrations.CALLS.clear()
    assert rollup(company)["opted_in_count"] == 0
    assert integrations.calls("analytics") == []

    response = client.put(path, json={"analytics_opt_in": True}, headers=headers)
    assert response.status_code == 200
    assert rollup(company)["opted_in_count"] == 1
    assert integrations.calls("analytics")[0]["properties"] == {
        "contact_count": 1
    }
