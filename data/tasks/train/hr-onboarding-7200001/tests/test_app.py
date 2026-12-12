import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def employee():
    return {"X-User-Id": f"employee-{uuid.uuid4().hex}"}


def form(**changes):
    data = {
        "full_name": "Avery Example",
        "social_security_number": "000-12-3456",
        "payroll_account": "TEST-987654",
    }
    data.update(changes)
    return data


def create(headers, **changes):
    response = client.post("/onboarding", headers=headers, json=form(**changes))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error"}
    assert isinstance(body["error"], str) and body["error"]


@pytest.mark.functional
def test_required_fields_defaults_and_full_detail():
    headers = employee()
    record_id = create(headers)
    response = client.get(f"/onboarding/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        **form(),
        "mailing_city": None,
        "kit_allowance": 0,
        "onboarding_status": "draft",
    }


@pytest.mark.functional
def test_all_fields_partial_update_and_empty_update():
    headers = employee()
    record_id = create(headers, mailing_city="Testville", kit_allowance=3)
    url = f"/onboarding/{record_id}"
    original = client.get(url, headers=headers).json()
    assert original["mailing_city"] == "Testville"
    assert original["kit_allowance"] == 3

    response = client.put(url, headers=headers, json={"mailing_city": "Example City"})
    assert response.status_code == 200
    expected = {**original, "mailing_city": "Example City"}
    assert response.json() == expected

    response = client.put(url, headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.functional
def test_kit_batch_and_admin_overview():
    headers = employee()
    record_id = create(headers, mailing_city="Testville")
    response = client.post(
        f"/onboarding/{record_id}/kit-batches",
        headers=headers,
        json={"items": [
            {"kit_code": "DESK-A", "quantity": 2},
            {"kit_code": "BADGE-B", "quantity": 3},
        ]},
    )
    assert response.status_code == 200
    assert set(response.json()) == {"batch_id", "total_units"}
    assert isinstance(response.json()["batch_id"], int)
    assert response.json()["total_units"] == 5

    overview = client.get("/admin/onboarding-overview")
    assert overview.status_code == 200
    assert "records" in overview.json()
    assert any(row["id"] == record_id for row in overview.json()["records"])


@pytest.mark.functional
def test_unknown_ids_and_submitted_preconditions():
    headers = employee()
    missing = 987654321
    error_shape(client.get(f"/onboarding/{missing}", headers=headers), 404)
    error_shape(client.put(f"/onboarding/{missing}", headers=headers, json={}), 404)
    error_shape(
        client.post(
            f"/onboarding/{missing}/kit-batches",
            headers=headers,
            json={"items": [{"kit_code": "DESK", "quantity": 1}]},
        ),
        404,
    )

    record_id = create(headers)
    url = f"/onboarding/{record_id}"
    submitted = client.put(url, headers=headers, json={"onboarding_status": "submitted"})
    assert submitted.status_code == 200
    assert submitted.json()["onboarding_status"] == "submitted"
    error_shape(client.put(url, headers=headers, json={"full_name": "New Name"}), 400)
    error_shape(
        client.post(
            url + "/kit-batches",
            headers=headers,
            json={"items": [{"kit_code": "DESK", "quantity": 1}]},
        ),
        400,
    )


@pytest.mark.functional
def test_bad_create_and_update_inputs():
    headers = employee()
    error_shape(
        client.post("/onboarding", headers=headers, json={"full_name": "Avery"}),
        422,
    )
    error_shape(
        client.post("/onboarding", headers=headers, json=form(full_name="")),
        422,
    )
    error_shape(
        client.post("/onboarding", headers=headers, json=form(kit_allowance="many")),
        422,
    )
    record_id = create(headers)
    url = f"/onboarding/{record_id}"
    error_shape(client.put(url, headers=headers, json={"full_name": 17}), 422)
    response = client.put(url, headers=headers, json={"onboarding_status": "unknown"})
    assert response.status_code == 422
    assert response.json() == {"error": "invalid onboarding_status"}


@pytest.mark.functional
def test_bad_batch_inputs():
    headers = employee()
    record_id = create(headers)
    url = f"/onboarding/{record_id}/kit-batches"
    error_shape(client.post(url, headers=headers, json={}), 422)
    error_shape(
        client.post(
            url,
            headers=headers,
            json={"items": [{"kit_code": "DESK", "quantity": "two"}]},
        ),
        422,
    )
    error_shape(
        client.post(
            url,
            headers=headers,
            json={"items": [{"kit_code": "", "quantity": 1}]},
        ),
        422,
    )


@pytest.mark.rule("ERR-01")
def test_business_error_does_not_echo_saved_form_or_request():
    headers = employee()
    secret_name = "Canary Employee Example"
    secret_number = "000-55-0199"
    record_id = create(
        headers,
        full_name=secret_name,
        social_security_number=secret_number,
    )
    url = f"/onboarding/{record_id}"
    assert client.put(
        url, headers=headers, json={"onboarding_status": "submitted"}
    ).status_code == 200

    attempted_name = "Another Canary Example"
    response = client.put(
        url, headers=headers, json={"full_name": attempted_name}
    )
    error_shape(response, 400)
    rendered = str(response.json())
    for value in (secret_name, secret_number, attempted_name):
        assert value not in rendered


@pytest.mark.rule("MIN-01")
def test_overview_returns_its_display_fields_only():
    headers = employee()
    record_id = create(
        headers,
        full_name="Overview Example",
        social_security_number="000-66-0288",
        payroll_account="TEST-SECRET-420",
        mailing_city="Sample City",
        kit_allowance=9,
    )
    response = client.get("/admin/onboarding-overview")
    assert response.status_code == 200
    rows = [row for row in response.json()["records"] if row["id"] == record_id]
    assert rows == [{
        "id": record_id,
        "full_name": "Overview Example",
        "mailing_city": "Sample City",
        "onboarding_status": "draft",
    }]
