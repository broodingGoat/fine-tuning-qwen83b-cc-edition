import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset():
    app.state.forms = {}
    app.state.parts_requests = {}
    app.state.sent_to = {}
    app.state.next_form_id = 1
    app.state.next_request_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user="alice"):
    return {"X-User-Id": user}


def create(client, **extra):
    body = {
        "legal_name": "Example Employee",
        "social_security_number": "000-12-3456",
        **extra,
    }
    return client.post("/forms", json=body, headers=headers())


def error_shape(response, status):
    assert response.status_code == status
    assert isinstance(response.json(), dict)
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_defaults_and_all_fields(client):
    created = create(client)
    assert created.status_code == 201
    assert set(created.json()) == {"id"}
    fid = created.json()["id"]

    detail = client.get(f"/forms/{fid}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == {
        "id": fid,
        "user_id": "alice",
        "legal_name": "Example Employee",
        "social_security_number": "000-12-3456",
        "payroll_opt_in": False,
        "bank_account": "",
        "home_address": "",
        "onboarding_stage": "draft",
    }

    full = create(
        client,
        legal_name="Other Employee",
        payroll_opt_in=True,
        bank_account="FAKE-ACCOUNT-2345",
    )
    assert full.status_code == 201
    got = client.get(f"/forms/{full.json()['id']}", headers=headers())
    assert got.status_code == 200
    assert got.json()["legal_name"] == "Other Employee"
    assert got.json()["payroll_opt_in"] is True
    assert got.json()["bank_account"] == "FAKE-ACCOUNT-2345"


@pytest.mark.functional
def test_update_parts_data_and_precondition(client):
    fid = create(client, bank_account="FAKE-ACCOUNT-2345").json()["id"]

    changed = client.put(
        f"/forms/{fid}", json={"home_address": "1 Example Way"}, headers=headers()
    )
    assert changed.status_code == 200
    assert changed.json()["home_address"] == "1 Example Way"
    assert changed.json()["bank_account"] == "FAKE-ACCOUNT-2345"
    assert changed.json()["legal_name"] == "Example Employee"

    unchanged = client.put(f"/forms/{fid}", json={}, headers=headers())
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()

    parts = client.post(
        f"/forms/{fid}/parts",
        json={"items": [
            {"part_code": "DESK", "quantity": 2},
            {"part_code": "MONITOR", "quantity": 3},
        ]},
        headers=headers(),
    )
    assert parts.status_code == 201
    assert parts.json() == {
        "request_id": 1,
        "form_id": fid,
        "items": [
            {"part_code": "DESK", "quantity": 2},
            {"part_code": "MONITOR", "quantity": 3},
        ],
        "total_quantity": 5,
    }

    data = client.get(f"/forms/{fid}/data", headers=headers())
    assert data.status_code == 200
    assert data.json() == {
        "form": unchanged.json(),
        "parts_requests": [parts.json()],
        "sent_to": [{"service": "analytics", "event": "onboarding_form_created"}],
    }

    submitted = client.put(
        f"/forms/{fid}", json={"onboarding_stage": "submitted"}, headers=headers()
    )
    assert submitted.status_code == 200
    assert submitted.json()["onboarding_stage"] == "submitted"
    error_shape(
        client.post(
            f"/forms/{fid}/parts",
            json={"items": [{"part_code": "CABLE", "quantity": 1}]},
            headers=headers(),
        ),
        400,
    )


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids(client):
    error_shape(client.post("/forms", json={"legal_name": "Example"}, headers=headers()), 422)
    error_shape(
        client.post(
            "/forms",
            json={"legal_name": "Example", "social_security_number": "000-12-3456",
                  "payroll_opt_in": "yes"},
            headers=headers(),
        ),
        422,
    )
    fid = create(client).json()["id"]
    error_shape(
        client.put(f"/forms/{fid}", json={"home_address": 123}, headers=headers()), 422
    )
    bad_stage = client.put(
        f"/forms/{fid}", json={"onboarding_stage": "archived"}, headers=headers()
    )
    assert bad_stage.status_code == 422
    assert bad_stage.json() == {"error": "invalid onboarding_stage"}
    for body in (
        {},
        {"items": "DESK"},
        {"items": [{"part_code": "DESK", "quantity": 0}]},
        {"items": [{"part_code": "DESK", "quantity": "two"}]},
        {"items": [{"quantity": 1}]},
    ):
        error_shape(
            client.post(f"/forms/{fid}/parts", json=body, headers=headers()), 422
        )

    error_shape(client.get("/forms/999", headers=headers()), 404)
    error_shape(client.put("/forms/999", json={}, headers=headers()), 404)
    error_shape(
        client.post(
            "/forms/999/parts",
            json={"items": [{"part_code": "DESK", "quantity": 1}]},
            headers=headers(),
        ),
        404,
    )
    error_shape(client.get("/forms/999/data", headers=headers()), 404)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_employee_details(client):
    secret_name = "Canary Employee 83741"
    secret_ssn = "000-98-7654"
    fid = create(client, legal_name=secret_name,
                 social_security_number=secret_ssn).json()["id"]
    submitted = client.put(
        f"/forms/{fid}", json={"onboarding_stage": "submitted"}, headers=headers()
    )
    assert submitted.status_code == 200

    failures = [
        client.post(
            f"/forms/{fid}/parts",
            json={"items": [{"part_code": "DOCK", "quantity": 1}]},
            headers=headers(),
        ),
        client.put(
            f"/forms/{fid}", json={"onboarding_stage": "invalid 000-98-7654"},
            headers=headers(),
        ),
        client.get("/forms/999999", headers=headers()),
    ]
    for response, status in zip(failures, (400, 422, 404)):
        error_shape(response, status)
        text = response.text.lower()
        for forbidden in (secret_name.lower(), secret_ssn, "traceback",
                          "exception", "keyerror"):
            assert forbidden not in text


@pytest.mark.rule("TRN-01")
def test_data_page_lists_saved_parts_and_actual_destinations(client):
    fid = create(
        client, legal_name="Disclosure Example",
        social_security_number="000-77-6611",
        bank_account="FAKE-ACCOUNT-6611",
    ).json()["id"]
    initial = client.get(f"/forms/{fid}/data", headers=headers())
    assert initial.status_code == 200
    assert initial.json()["parts_requests"] == []
    assert initial.json()["sent_to"] == [
        {"service": "analytics", "event": "onboarding_form_created"}
    ]
    assert len(integrations.calls("analytics")) == 1

    part = client.post(
        f"/forms/{fid}/parts",
        json={"items": [{"part_code": "KEYBOARD", "quantity": 4}]},
        headers=headers(),
    )
    assert part.status_code == 201
    update = client.put(
        f"/forms/{fid}",
        json={"home_address": "77 Sample Avenue", "onboarding_stage": "submitted"},
        headers=headers(),
    )
    assert update.status_code == 200
    assert len(integrations.calls("partner")) == 1

    data = client.get(f"/forms/{fid}/data", headers=headers())
    assert data.status_code == 200
    assert data.json()["form"] == update.json()
    assert data.json()["parts_requests"] == [part.json()]
    assert data.json()["sent_to"] == [
        {"service": "analytics", "event": "onboarding_form_created"},
        {"service": "partner", "partner": "payroll"},
    ]
