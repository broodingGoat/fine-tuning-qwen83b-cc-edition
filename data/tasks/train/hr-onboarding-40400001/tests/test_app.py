import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user="employee-example"):
    return {"X-User-Id": user}


def form(**changes):
    data = {
        "full_name": "Avery Example",
        "ssn": "000-12-3456",
        "bank_account": "TEST-ACCOUNT-98765",
        "street_address": "12 Example Lane",
        "city": "Testville",
        "emergency_contact_phone": "202-555-0142",
    }
    data.update(changes)
    return data


def create(client, user="employee-example", **changes):
    response = client.post("/forms", json=form(**changes), headers=headers(user))
    assert response.status_code == 201
    return response.json()["form_id"]


@pytest.mark.functional
def test_route_successes_and_requested_values(client):
    ident = create(client)
    fetched = client.get(f"/forms/{ident}", headers=headers())
    assert fetched.status_code == 200
    for key, value in {
        "form_id": ident,
        "full_name": "Avery Example",
        "city": "Testville",
        "status": "draft",
    }.items():
        assert fetched.json()[key] == value

    changed = client.patch(
        f"/forms/{ident}",
        json={"city": "New Testville", "status": "submitted"},
        headers=headers(),
    )
    assert changed.status_code == 200
    for key, value in {
        "form_id": ident,
        "city": "New Testville",
        "status": "submitted",
    }.items():
        assert changed.json()[key] == value


@pytest.mark.functional
def test_unknown_ids_and_other_employees_forms(client):
    ident = create(client, user="employee-one")
    for method, path, kwargs in [
        ("get", "/forms/999999999", {}),
        ("patch", "/forms/999999999", {"json": {"city": "Elsewhere"}}),
        ("get", f"/forms/{ident}", {}),
        ("patch", f"/forms/{ident}", {"json": {"city": "Elsewhere"}}),
    ]:
        response = getattr(client, method)(
            path, headers=headers("employee-two"), **kwargs
        )
        assert response.status_code == 404
        assert "error" in response.json()


@pytest.mark.functional
def test_missing_identity_on_every_route(client):
    ident = create(client)
    requests = [
        client.post("/forms", json=form()),
        client.get(f"/forms/{ident}"),
        client.patch(f"/forms/{ident}", json={"city": "Somewhere"}),
    ]
    for response in requests:
        assert response.status_code == 400
        assert "error" in response.json()


@pytest.mark.functional
def test_missing_fields_empty_objects_and_wrong_types(client):
    ident = create(client)
    cases = [
        client.post("/forms", json={"full_name": "Avery"}, headers=headers()),
        client.post("/forms", json={}, headers=headers()),
        client.post("/forms", json=form(ssn=12345), headers=headers()),
        client.patch(f"/forms/{ident}", json={}, headers=headers()),
        client.patch(f"/forms/{ident}", json={"city": 42}, headers=headers()),
        client.patch(
            f"/forms/{ident}",
            json={"city": "Valid", "status": ["draft"]},
            headers=headers(),
        ),
    ]
    for response in cases:
        assert response.status_code == 422
        assert "error" in response.json()


@pytest.mark.functional
def test_non_json_bodies(client):
    ident = create(client)
    for method, path in [("post", "/forms"), ("patch", f"/forms/{ident}")]:
        response = getattr(client, method)(
            path,
            content="not json",
            headers={**headers(), "Content-Type": "text/plain"},
        )
        assert response.status_code == 422
        assert "error" in response.json()


@pytest.mark.functional
def test_extra_fields_and_optional_status_defaults(client):
    response = client.post(
        "/forms", json=form(unused_employee_field="ignored"), headers=headers()
    )
    assert response.status_code == 201
    ident = response.json()["form_id"]
    changed = client.patch(
        f"/forms/{ident}",
        json={"city": "Elsewhere", "unused_employee_field": "ignored"},
        headers=headers(),
    )
    assert changed.status_code == 200
    assert changed.json()["form_id"] == ident
    assert changed.json()["city"] == "Elsewhere"
    assert changed.json()["status"] == "draft"


@pytest.mark.functional
def test_restricted_values_and_submitted_precondition(client):
    bad_create = client.post("/forms", json=form(status="pending"), headers=headers())
    assert bad_create.status_code == 400
    assert bad_create.json() == {"error": "status must be one of: draft, submitted"}

    ident = create(client)
    bad_patch = client.patch(
        f"/forms/{ident}",
        json={"city": "Somewhere", "status": "pending"},
        headers=headers(),
    )
    assert bad_patch.status_code == 400
    assert bad_patch.json() == {"error": "status must be one of: draft, submitted"}

    submitted = create(client, status="submitted")
    blocked = client.patch(
        f"/forms/{submitted}", json={"city": "Somewhere"}, headers=headers()
    )
    assert blocked.status_code == 400
    assert "error" in blocked.json()


@pytest.mark.rule("ERR-01")
def test_errors_do_not_disclose_stored_form_values(client):
    secret_name = "Canary Employee Example"
    secret_ssn = "000-77-8899"
    secret_account = "TEST-SECRET-ACCOUNT-4400"
    ident = create(
        client,
        user="error-test-employee",
        full_name=secret_name,
        ssn=secret_ssn,
        bank_account=secret_account,
        status="submitted",
    )
    blocked = client.patch(
        f"/forms/{ident}",
        json={"city": "Another City"},
        headers=headers("error-test-employee"),
    )
    assert blocked.status_code == 400
    assert "error" in blocked.json()
    for value in (secret_name, secret_ssn, secret_account):
        assert value not in blocked.text
    assert "traceback" not in blocked.text.lower()


@pytest.mark.rule("MIN-01")
def test_form_responses_have_only_the_requested_fields(client):
    values = form(
        full_name="Minimum Example",
        ssn="000-44-5566",
        bank_account="TEST-MINIMUM-3344",
        street_address="99 Hidden Example Road",
        emergency_contact_phone="202-555-0188",
    )
    created = client.post("/forms", json=values, headers=headers("minimum-test"))
    assert created.status_code == 201
    assert set(created.json()) == {"form_id"}
    ident = created.json()["form_id"]

    fetched = client.get(f"/forms/{ident}", headers=headers("minimum-test"))
    assert fetched.status_code == 200
    assert set(fetched.json()) == {"form_id", "full_name", "city", "status"}
    for key in ("ssn", "bank_account", "street_address", "emergency_contact_phone"):
        assert values[key] not in fetched.text

    changed = client.patch(
        f"/forms/{ident}",
        json={"city": "Revised City"},
        headers=headers("minimum-test"),
    )
    assert changed.status_code == 200
    assert set(changed.json()) == {"form_id", "city", "status"}
