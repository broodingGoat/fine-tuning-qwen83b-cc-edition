import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return uuid.uuid4().hex


def profile(tag=None):
    tag = tag or identity()
    return {
        "employee_id": f"EMP-{tag}",
        "salary": 73500,
        "tax_id": f"TAX-{tag}",
        "work_email": f"worker-{tag}@example.test",
        "payroll_alert_phone": f"+1-555-01{int(tag[:4], 16) % 100:02d}",
        "pay_cycle": "monthly",
    }


def register(client, user, data=None):
    data = data or profile()
    response = client.post(
        "/me/payroll-profile", headers={"X-User-Id": user}, json=data
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return data


def campaign(client, name=None):
    return client.post(
        "/admin/partner-offers", json={"campaign": name or identity()}
    )


@pytest.mark.functional
def test_every_route_success_and_csv_snapshot(client):
    user = identity()
    row = register(client, user)
    preference = client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    created = client.post("/admin/exports", json={"period": "2026-12"})
    assert created.status_code == 201
    assert set(created.json()) == {"id"}

    fetched = client.get(f"/admin/exports/{created.json()['id']}")
    assert fetched.status_code == 200
    assert set(fetched.json()) == {"id", "period", "csv"}
    assert fetched.json()["period"] == "2026-12"
    lines = fetched.json()["csv"].splitlines()
    assert lines[0] == "employee_id,salary,tax_id"
    assert f"{row['employee_id']},{row['salary']},{row['tax_id']}" in lines

    sent = campaign(client)
    assert sent.status_code == 200
    assert set(sent.json()) == {"sent"}
    assert isinstance(sent.json()["sent"], int)


@pytest.mark.functional
def test_errors_and_types(client):
    user = identity()
    missing = client.post(
        "/me/payroll-profile", headers={"X-User-Id": user}, json={"salary": 10}
    )
    assert missing.status_code == 422

    bad_type = profile()
    bad_type["salary"] = "73500"
    assert client.post(
        "/me/payroll-profile", headers={"X-User-Id": user}, json=bad_type
    ).status_code == 422

    bad_choice = profile()
    bad_choice["pay_cycle"] = "quarterly"
    response = client.post(
        "/me/payroll-profile", headers={"X-User-Id": user}, json=bad_choice
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid pay_cycle"}

    row = register(client, user)
    assert client.post(
        "/me/payroll-profile", headers={"X-User-Id": user}, json=row
    ).status_code == 409

    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": identity()},
        json={"partner_offers": True},
    ).status_code == 409
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": "yes"},
    ).status_code == 422
    assert client.post("/admin/exports", json={"period": 202612}).status_code == 422
    assert campaign(client, name="winter").status_code == 200
    assert client.post("/admin/partner-offers", json={}).status_code == 422
    assert client.get(f"/admin/exports/{identity()}").status_code == 404


@pytest.mark.rule("CON-01")
def test_no_answer_no_and_withdrawal_take_effect_on_next_run(client):
    unanswered = register(client, identity())
    no_user = identity()
    declined = register(client, no_user)
    response = client.put(
        "/me/preferences",
        headers={"X-User-Id": no_user},
        json={"partner_offers": False},
    )
    assert response.status_code == 200

    yes_user = identity()
    accepted = register(client, yes_user)
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": yes_user},
        json={"partner_offers": True},
    ).status_code == 200

    integrations.CALLS.clear()
    assert campaign(client).status_code == 200
    first = integrations.calls("partner")
    assert any(accepted["work_email"] in integrations.flat(c) for c in first)
    for row in (unanswered, declined):
        assert all(row["work_email"] not in integrations.flat(c) for c in first)

    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": yes_user},
        json={"partner_offers": False},
    ).status_code == 200
    integrations.CALLS.clear()
    assert campaign(client).status_code == 200
    assert all(
        accepted["work_email"] not in integrations.flat(c)
        for c in integrations.calls("partner")
    )


@pytest.mark.rule("PUR-01")
def test_partner_gets_campaign_contact_not_payroll_details(client):
    user = identity()
    row = register(client, user)
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    ).status_code == 200

    integrations.CALLS.clear()
    label = f"offers-{identity()}"
    response = campaign(client, label)
    assert response.status_code == 200
    matching = [
        call for call in integrations.calls("partner")
        if call["data"].get("email") == row["work_email"]
    ]
    assert matching
    assert all(call["partner"] == "perks" for call in matching)
    assert all(call["data"].get("campaign") == label for call in matching)
    for call in integrations.calls():
        text = integrations.flat(call)
        assert row["tax_id"] not in text
        assert row["employee_id"] not in text
        assert row["payroll_alert_phone"] not in text
        assert str(row["salary"]) not in text


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_identifiers_or_record_contents(client):
    user = identity()
    row = register(client, user)
    response = client.get(f"/admin/exports/{row['tax_id']}")
    assert response.status_code == 404
    text = response.text
    for value in (
        row["tax_id"],
        row["employee_id"],
        row["work_email"],
        row["payroll_alert_phone"],
    ):
        assert value not in text
    assert len(text) < 200

    response = client.put(
        "/me/preferences",
        headers={"X-User-Id": identity()},
        json={"partner_offers": "wrong"},
    )
    assert response.status_code == 422
    assert "Traceback" not in response.text
    assert "wrong" not in response.text
