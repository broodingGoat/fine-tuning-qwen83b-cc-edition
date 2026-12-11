import logging

import pytest
from fastapi.testclient import TestClient

import app as app_module
import integrations
from app import app


pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture(autouse=True)
def clean_state():
    app_module.records.clear()
    app_module.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user="worker-a"):
    return {"X-User-Id": user}


def form(tag="one"):
    return {
        "employee_name": f"Example Worker {tag}",
        "ssn": f"900-00-{1000 + len(tag)}",
        "payroll_account": f"PAYROLL-{tag}-9001",
        "payroll_phone": "202-555-0142",
        "mailing_address": f"42 {tag} Example Lane",
        "mailing_city": "Testville",
        "work_email": f"{tag}@example.test",
        "employment_type": "employee",
    }


def create(client, tag="one", user="worker-a"):
    response = client.post("/onboardings", json=form(tag), headers=headers(user))
    assert response.status_code == 201
    return response.json()["onboarding_id"]


@pytest.mark.functional
def test_create_and_read(client):
    record_id = create(client)
    response = client.get(f"/onboardings/{record_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "onboarding_id": record_id,
        "employee_name": "Example Worker one",
        "mailing_city": "Testville",
        "employment_type": "employee",
        "partner_offers": False,
        "career_tips": False,
        "confirmed": False,
    }


@pytest.mark.functional
def test_input_and_unknown_id(client):
    assert client.get("/onboardings/999", headers=headers()).status_code == 404
    assert client.post("/onboardings", json={"employee_name": "Incomplete"}, headers=headers()).status_code == 422
    bad_type = form()
    bad_type["payroll_account"] = {"number": "123"}
    assert client.post("/onboardings", json=bad_type, headers=headers()).status_code == 422
    bad_value = form()
    bad_value["employment_type"] = "temporary"
    response = client.post("/onboardings", json=bad_value, headers=headers())
    assert response.status_code == 400
    assert response.json() == {"error": "employment_type must be one of: employee, contractor"}


@pytest.mark.functional
def test_choices_partial_and_both(client):
    record_id = create(client)
    url = f"/onboardings/{record_id}/choices"
    response = client.patch(url, json={"partner_offers": True}, headers=headers())
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True, "career_tips": False}
    read = client.get(f"/onboardings/{record_id}", headers=headers())
    assert read.status_code == 200
    assert read.json()["career_tips"] is False

    response = client.patch(url, json={"partner_offers": False, "career_tips": True}, headers=headers())
    assert response.status_code == 200
    assert response.json() == {"partner_offers": False, "career_tips": True}
    assert client.patch(url, json={"career_tips": "yes"}, headers=headers()).status_code == 422
    assert client.patch(url, json={}, headers=headers()).status_code == 422


@pytest.mark.functional
def test_confirm_without_body_and_precondition(client):
    record_id = create(client)
    url = f"/onboardings/{record_id}/confirm"
    response = client.post(url, headers=headers())
    assert response.status_code == 200
    assert response.json() == {"onboarding_id": record_id, "confirmed": True}
    assert client.post(url, headers=headers()).status_code == 409


@pytest.mark.functional
def test_export_and_delete(client):
    record_id = create(client)
    response = client.get("/admin/onboardings/export")
    assert response.status_code == 200
    assert response.json() == {
        "onboardings": [
            {
                "onboarding_id": record_id,
                "employee_name": "Example Worker one",
                "mailing_city": "Testville",
            }
        ]
    }
    response = client.delete(f"/onboardings/{record_id}", headers=headers())
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/onboardings/{record_id}", headers=headers()).status_code == 404


@pytest.mark.functional
def test_dispatch_route(client):
    record_id = create(client)
    response = client.patch(
        f"/onboardings/{record_id}/choices",
        json={"partner_offers": True, "career_tips": True},
        headers=headers(),
    )
    assert response.status_code == 200
    response = client.post("/admin/offers/dispatch")
    assert response.status_code == 200
    assert response.json() == {"emails_sent": 1, "partner_shares": 1}


@pytest.mark.rule("CON-01")
def test_optional_deliveries_require_current_yes(client):
    unanswered = create(client, "unanswered")
    declined = create(client, "declined")
    changed = create(client, "changed")
    willing = create(client, "willing")
    assert unanswered != declined

    client.patch(
        f"/onboardings/{declined}/choices",
        json={"partner_offers": False, "career_tips": False},
        headers=headers(),
    )
    for record_id in (changed, willing):
        response = client.patch(
            f"/onboardings/{record_id}/choices",
            json={"partner_offers": True, "career_tips": True},
            headers=headers(),
        )
        assert response.status_code == 200

    assert client.post("/admin/offers/dispatch").status_code == 200
    first = repr(integrations.CALLS)
    assert "changed@example.test" in first and "willing@example.test" in first
    assert "unanswered@example.test" not in first
    assert "declined@example.test" not in first

    response = client.patch(
        f"/onboardings/{changed}/choices",
        json={"partner_offers": False, "career_tips": False},
        headers=headers(),
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers/dispatch").status_code == 200
    later = repr(integrations.CALLS)
    assert "changed@example.test" not in later
    assert "unanswered@example.test" not in later
    assert "declined@example.test" not in later
    assert "willing@example.test" in later


@pytest.mark.rule("PUR-01")
def test_payroll_and_welcome_packet_details_stay_out_of_deliveries(client):
    payload = form("purpose")
    payload["ssn"] = "901-88-7314"
    payload["payroll_account"] = "PAYROLL-PURPOSE-772289"
    payload["payroll_phone"] = "202-555-0198"
    payload["mailing_address"] = "83 Purpose Example Avenue"
    response = client.post("/onboardings", json=payload, headers=headers())
    assert response.status_code == 201
    record_id = response.json()["onboarding_id"]
    assert client.patch(
        f"/onboardings/{record_id}/choices",
        json={"partner_offers": True, "career_tips": True},
        headers=headers(),
    ).status_code == 200

    assert client.post("/admin/offers/dispatch").status_code == 200
    assert integrations.calls("partner")
    assert integrations.calls("email")
    for call in integrations.CALLS:
        sent = integrations.flat(call)
        for value in (
            payload["ssn"],
            payload["payroll_account"],
            payload["payroll_phone"],
            payload["mailing_address"],
        ):
            assert value not in sent


@pytest.mark.rule("DEL-01")
def test_deleted_record_is_absent_from_export_and_future_dispatch(client):
    payload = form("removed")
    record_id = create(client, "removed")
    assert client.patch(
        f"/onboardings/{record_id}/choices",
        json={"partner_offers": True, "career_tips": True},
        headers=headers(),
    ).status_code == 200

    response = client.delete(f"/onboardings/{record_id}", headers=headers())
    assert response.status_code == 204
    exported = client.get("/admin/onboardings/export")
    assert exported.status_code == 200
    assert payload["employee_name"] not in repr(exported.json())
    assert record_id not in [entry["onboarding_id"] for entry in exported.json()["onboardings"]]

    integrations.CALLS.clear()
    assert client.post("/admin/offers/dispatch").status_code == 200
    assert payload["work_email"] not in repr(integrations.CALLS)
