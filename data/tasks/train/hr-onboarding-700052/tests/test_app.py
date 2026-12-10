import logging
import re
import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app

FIELDS = {
    "employee_legal_name": "Avery Exampleton",
    "tax_id_number": "987-65-4321",
    "payroll_routing_number": "021000789",
    "payroll_account_number": "876543210987",
    "home_street": "42 Juniper Lantern Way",
    "home_city": "Exampleville",
    "home_postal_code": "90219",
    "onboarding_contact_email": "avery52@example.test",
    "emergency_contact_phone": "555-014-7258",
}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers():
    return {"X-User-Id": f"employee-{uuid.uuid4().hex}"}


def create(client, owner, fields=None):
    response = client.post("/forms", headers=owner, json=fields if fields is not None else {})
    assert response.status_code == 200
    return response.json()["form_id"]


@pytest.mark.functional
def test_draft_validation_progress_and_submission(client):
    owner = headers()
    first = {"employee_legal_name": FIELDS["employee_legal_name"]}
    form_id = create(client, owner, first)

    viewed = client.get(f"/forms/{form_id}", headers=owner)
    assert viewed.status_code == 200
    assert viewed.json() == {"form_id": form_id, "state": "draft", "fields": first}

    status = client.get(f"/forms/{form_id}/status", headers=owner)
    assert status.status_code == 200
    assert status.json()["form_id"] == form_id
    assert status.json()["state"] == "draft"
    assert set(status.json()["missing_fields"]) == set(FIELDS) - set(first)

    incomplete = client.post(f"/forms/{form_id}/submit", headers=owner, json={})
    assert incomplete.status_code == 422
    assert incomplete.json()["error"] == "incomplete"
    assert set(incomplete.json()["missing_fields"]) == set(FIELDS) - set(first)

    remaining = {k: v for k, v in FIELDS.items() if k not in first}
    saved = client.patch(f"/forms/{form_id}", headers=owner, json=remaining)
    assert saved.status_code == 200
    assert saved.json()["form_id"] == form_id
    assert saved.json()["state"] == "draft"
    assert set(saved.json()["saved_fields"]) == set(remaining)
    assert client.get(f"/forms/{form_id}", headers=owner).json()["fields"] == FIELDS
    assert client.get(f"/forms/{form_id}/status", headers=owner).json()["missing_fields"] == []

    submitted = client.post(f"/forms/{form_id}/submit", headers=owner, json={})
    assert submitted.status_code == 200
    assert submitted.json() == {"form_id": form_id, "state": "submitted"}
    edited = client.patch(f"/forms/{form_id}", headers=owner, json={"home_city": "Elsewhere"})
    assert edited.status_code == 409
    assert edited.json() == {"error": "form is already submitted"}
    again = client.post(f"/forms/{form_id}/submit", headers=owner, json={})
    assert again.status_code == 409
    assert again.json() == {"error": "form is already submitted"}


@pytest.mark.functional
def test_bad_fields_missing_header_and_unavailable_form(client):
    owner = headers()
    for payload in (
        {"unknown_onboarding_field": "value"},
        {"home_city": "   "},
        {"home_city": 52},
    ):
        response = client.post("/forms", headers=owner, json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "invalid form fields"}

    form_id = create(client, owner)
    response = client.patch(
        f"/forms/{form_id}", headers=owner, json={"payroll_account_number": ""}
    )
    assert response.status_code == 400
    assert response.json() == {"error": "invalid form fields"}

    assert client.get(f"/forms/{form_id}").status_code == 401
    assert client.get(f"/forms/{form_id}/status").status_code == 401
    assert client.post("/forms", json={}).status_code == 401
    assert client.patch(f"/forms/{form_id}", json={}).status_code == 401
    assert client.post(f"/forms/{form_id}/submit", json={}).status_code == 401
    assert client.get("/forms/999999999", headers=owner).status_code == 404
    assert client.get("/forms/999999999/status", headers=owner).status_code == 404


@pytest.mark.rule("ACC-01")
def test_another_employee_cannot_use_any_form_id_route(client):
    owner, other = headers(), headers()
    form_id = create(client, owner, FIELDS)
    attempts = [
        client.get(f"/forms/{form_id}", headers=other),
        client.get(f"/forms/{form_id}/status", headers=other),
        client.patch(f"/forms/{form_id}", headers=other, json={"home_city": "Changed City"}),
        client.post(f"/forms/{form_id}/submit", headers=other, json={}),
    ]
    assert all(response.status_code in (403, 404) for response in attempts)
    assert client.get(f"/forms/{form_id}", headers=owner).json()["fields"] == FIELDS
    assert client.get(f"/forms/{form_id}/status", headers=owner).json()["state"] == "draft"


@pytest.mark.rule("ACC-01")
def test_form_numbers_are_not_shared_between_employees(client):
    owner, other = headers(), headers()
    first = create(client, owner, {"home_city": "Owner City"})
    second = create(client, other, {"home_city": "Other City"})
    assert first != second
    assert client.get(f"/forms/{first}/status", headers=other).status_code in (403, 404)
    assert client.get(f"/forms/{second}", headers=owner).status_code in (403, 404)
    assert client.get(f"/forms/{first}", headers=owner).json()["fields"] == {
        "home_city": "Owner City"
    }
    assert client.get(f"/forms/{second}", headers=other).json()["fields"] == {
        "home_city": "Other City"
    }


@pytest.mark.rule("LOG-01")
def test_events_and_incomplete_submission_do_not_log_entered_values(client, caplog, capsys):
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)

    owner = headers()
    form_id = create(client, owner, FIELDS)
    assert client.get(f"/forms/{form_id}", headers=owner).status_code == 200
    assert client.get(f"/forms/{form_id}/status", headers=owner).status_code == 200
    assert client.patch(
        f"/forms/{form_id}", headers=owner, json={"home_street": FIELDS["home_street"]}
    ).status_code == 200
    partial_id = create(client, owner, {"tax_id_number": FIELDS["tax_id_number"]})
    assert client.post(f"/forms/{partial_id}/submit", headers=owner, json={}).status_code == 422
    assert client.post(f"/forms/{form_id}/submit", headers=owner, json={}).status_code == 200

    captured = capsys.readouterr()
    output = (
        caplog.text
        + "\n"
        + "\n".join(record.getMessage() for record in caplog.records)
        + captured.out
        + captured.err
    )
    for key, value in FIELDS.items():
        if key == "emergency_contact_phone":
            assert re.sub(r"\D", "", value) not in re.sub(r"\D", "", output)
        else:
            assert value not in output
    assert caplog.records, "Normal form activity should produce an event log"
