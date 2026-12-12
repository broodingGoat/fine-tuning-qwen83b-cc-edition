import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "hire-101"}
BASE = {
    "new_hire_name": "Avery Example",
    "government_id_number": "000-55-0142",
    "payroll_account_number": "FAKE-ACCT-84017",
    "kit_delivery_address": "42 Sample Lane, Testville",
    "start_day": "2031-01-03",
    "employment_group": "engineering",
}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    return client.post("/onboardings", headers=HEADERS, json={**BASE, **changes})


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_create_read_and_dispatch():
    made = create()
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    record_id = made.json()["id"]

    read = client.get(f"/onboardings/{record_id}", headers=HEADERS)
    assert read.status_code == 200
    assert read.json() == {
        "id": record_id,
        "new_hire_name": BASE["new_hire_name"],
        "start_day": BASE["start_day"],
        "employment_group": "engineering",
        "delivery_status": "pending",
    }

    sent = client.post(f"/onboardings/{record_id}/dispatch", headers=HEADERS, json={})
    assert sent.status_code == 200
    assert sent.json() == {"id": record_id, "delivery_status": "sent"}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "shipping@example.test",
        "subject": "Starter kit delivery",
        "body": "Avery Example | 42 Sample Lane, Testville",
    }]


@pytest.mark.functional
def test_daily_summary():
    day = "2031-05-31"
    assert create(start_day=day).status_code == 201
    assert create(start_day=day).status_code == 201
    response = client.post("/admin/daily-summary", json={
        "day": day, "employment_group": "engineering",
    })
    assert response.status_code == 200
    assert response.json() == {
        "day": day, "employment_group": "engineering", "count": 2,
    }
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "dashboard@example.test",
        "subject": "Daily sign-ups",
        "body": "engineering | 2",
    }]


@pytest.mark.functional
def test_validation_unknown_id_and_precondition():
    error_shape(client.get("/onboardings/999999", headers=HEADERS), 404)
    error_shape(client.post("/onboardings/999999/dispatch", headers=HEADERS, json={}), 404)
    error_shape(create(payroll_account_number=17), 422)
    error_shape(create(kit_delivery_address=None), 422)
    error_shape(create(start_day="not-a-date"), 422)
    bad_group = create(employment_group="sales")
    assert bad_group.status_code == 422
    assert bad_group.json() == {"error": "invalid employment_group"}
    error_shape(client.post("/admin/daily-summary", json={
        "day": 123, "employment_group": "engineering",
    }), 422)
    invalid = client.post("/admin/daily-summary", json={
        "day": "2031-01-03", "employment_group": "sales",
    })
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid employment_group"}

    record_id = create().json()["id"]
    assert client.post(f"/onboardings/{record_id}/dispatch",
                       headers=HEADERS, json={}).status_code == 200
    error_shape(client.post(f"/onboardings/{record_id}/dispatch",
                            headers=HEADERS, json={}), 409)


@pytest.mark.rule("PUR-01")
def test_delivery_and_dashboard_service_payloads():
    values = {
        "new_hire_name": "Morgan Purposecanary",
        "government_id_number": "000-55-7791",
        "payroll_account_number": "FAKE-PAY-7791",
        "kit_delivery_address": "7791 Purposecanary Crescent",
        "start_day": "2031-02-04",
    }
    record_id = create(**values).json()["id"]
    assert not integrations.CALLS
    assert client.post(f"/onboardings/{record_id}/dispatch",
                       headers=HEADERS, json={}).status_code == 200

    delivery = integrations.calls("email")
    assert len(delivery) == 1
    assert delivery[0] == {
        "service": "email", "to": "shipping@example.test",
        "subject": "Starter kit delivery",
        "body": "Morgan Purposecanary | 7791 Purposecanary Crescent",
    }
    assert all(values[k] not in integrations.flat(delivery[0])
               for k in ("government_id_number", "payroll_account_number"))

    request = {"day": "2031-02-04", "employment_group": "engineering"}
    for _ in range(2):  # The dashboard may be retried.
        result = client.post("/admin/daily-summary", json=request)
        assert result.status_code == 200
        assert result.json()["count"] == 1
    dashboard = [call for call in integrations.calls("email")
                 if call["to"] == "dashboard@example.test"]
    assert len(dashboard) == 2
    for call in dashboard:
        assert call == {
            "service": "email", "to": "dashboard@example.test",
            "subject": "Daily sign-ups", "body": "engineering | 1",
        }
        assert all(value not in integrations.flat(call) for value in values.values())


@pytest.mark.rule("PUR-01")
def test_failed_requests_and_dispatch_retry_do_not_send_extra_values():
    record_id = create(
        new_hire_name="Riley Retrycanary",
        government_id_number="000-55-8832",
        payroll_account_number="FAKE-PAY-8832",
        kit_delivery_address="8832 Retrycanary Road",
        start_day="2031-02-05",
    ).json()["id"]
    assert client.post(f"/onboardings/{record_id}/dispatch",
                       headers=HEADERS, json={}).status_code == 200
    before = list(integrations.CALLS)
    error_shape(client.post(f"/onboardings/{record_id}/dispatch",
                            headers=HEADERS, json={}), 409)
    error_shape(client.post("/onboardings/999999/dispatch",
                            headers=HEADERS, json={}), 404)
    error_shape(client.post("/admin/daily-summary", json={
        "day": "2031-02-05", "employment_group": "8832 Retrycanary Road",
    }), 422)
    assert integrations.CALLS == before


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_echo_submitted_values():
    canary = "ERRCANARY-SECRET-99218"
    requests = [
        create(new_hire_name=canary, employment_group=canary),
        create(kit_delivery_address=canary, payroll_account_number=42),
        client.post("/admin/daily-summary", json={
            "day": "2031-04-01", "employment_group": canary,
        }),
        client.post("/admin/daily-summary", json={
            "day": canary, "employment_group": "operations",
        }),
        client.get("/onboardings/999999", headers=HEADERS),
    ]
    for response in requests:
        assert response.status_code in (404, 422)
        error_shape(response, response.status_code)
        message = response.json()["error"]
        assert 0 < len(message) <= 100
        assert canary not in response.text
        assert "Traceback" not in response.text
        assert "Exception" not in response.text


@pytest.mark.rule("ERR-01")
def test_precondition_and_missing_identity_errors():
    record_id = create().json()["id"]
    assert client.post(f"/onboardings/{record_id}/dispatch",
                       headers=HEADERS, json={}).status_code == 200
    error_shape(client.post(f"/onboardings/{record_id}/dispatch",
                            headers=HEADERS, json={}), 409)
    error_shape(client.get(f"/onboardings/{record_id}"), 422)
