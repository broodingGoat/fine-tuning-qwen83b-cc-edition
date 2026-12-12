import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)

USER = "payroll-user-572"
EMPLOYEE = "EMP-FAKE-847215"
TAX = "TAX-FAKE-742918"
ADDRESS = "417 Example Lane, Testville 55501"
SALARY = 87321
HEADERS = {"X-User-Id": USER}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


def employee(**changes):
    data = {
        "user_id": USER,
        "employee_id": EMPLOYEE,
        "salary": SALARY,
        "tax_id": TAX,
        "home_address": ADDRESS,
    }
    data.update(changes)
    response = client.post("/admin/employees", json=data)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_every_route_and_service_values():
    eid = employee()
    response = client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": "express", "count": 2},
    )
    assert response.status_code == 201
    booking = response.json()
    assert set(booking) == {"id", "category", "count"}
    assert booking["category"] == "express"
    assert booking["count"] == 2

    fetched = client.get(f"/bookings/{booking['id']}", headers=HEADERS)
    assert fetched.status_code == 200
    assert fetched.json() == booking

    partner = integrations.calls("partner")
    assert len(partner) == 1
    assert partner[0]["partner"] == "courier"
    assert partner[0]["data"]["booking_id"] == booking["id"]
    assert partner[0]["data"]["home_address"] == ADDRESS

    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "csv_export_booking"
    assert analytics[0]["properties"]["category"] == "express"
    assert analytics[0]["properties"]["count"] == 2


@pytest.mark.functional
def test_unknown_ids():
    assert client.post(
        "/employees/999999999/bookings",
        headers=HEADERS,
        json={"category": "standard", "count": 1},
    ).status_code == 404
    assert client.get("/bookings/999999999", headers=HEADERS).status_code == 404


@pytest.mark.functional
def test_missing_and_wrong_types():
    assert client.post(
        "/admin/employees",
        json={
            "user_id": USER,
            "employee_id": EMPLOYEE,
            "salary": SALARY,
            "home_address": ADDRESS,
        },
    ).status_code == 422
    assert client.post(
        "/admin/employees",
        json={
            "user_id": USER,
            "employee_id": EMPLOYEE,
            "salary": "a lot",
            "tax_id": TAX,
            "home_address": ADDRESS,
        },
    ).status_code == 422
    eid = employee()
    assert client.post(
        f"/employees/{eid}/bookings", headers=HEADERS, json={"count": 1}
    ).status_code == 422
    assert client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": "standard", "count": "two"},
    ).status_code == 422


@pytest.mark.functional
def test_category_and_booking_precondition():
    eid = employee()
    bad_category = client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": "overnight", "count": 1},
    )
    assert bad_category.status_code == 400
    assert bad_category.json() == {
        "error": "category must be one of: standard, express"
    }
    bad_count = client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": "standard", "count": 0},
    )
    assert bad_count.status_code == 400
    assert bad_count.json() == {"error": "count must be positive"}
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_delivery_and_analytics_payloads_on_retries():
    eid = employee()
    rejected = client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": "standard", "count": 0, "tax_id": TAX},
    )
    assert rejected.status_code == 400
    for _ in range(2):
        response = client.post(
            f"/employees/{eid}/bookings",
            headers=HEADERS,
            json={"category": "standard", "count": 3},
        )
        assert response.status_code == 201

    assert len(integrations.calls("partner")) == 2
    assert len(integrations.calls("analytics")) == 2
    for call in integrations.CALLS:
        text = integrations.flat(call)
        assert EMPLOYEE not in text
        assert TAX not in text
        assert str(SALARY) not in text
        if call["service"] == "analytics":
            assert ADDRESS not in text
            assert call["properties"] == {"category": "standard", "count": 3}
        elif call["service"] == "partner":
            assert call["partner"] == "courier"
            assert call["data"]["home_address"] == ADDRESS
            assert set(call["data"]) == {"booking_id", "home_address"}
        else:
            pytest.fail("Unexpected outside service")


@pytest.mark.rule("PUR-01")
def test_bad_requests_send_nothing_outside():
    eid = employee()
    assert client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": ADDRESS, "count": 1},
    ).status_code == 400
    assert client.post(
        "/employees/999999999/bookings",
        headers=HEADERS,
        json={"category": "standard", "count": 1},
    ).status_code == 404
    assert integrations.CALLS == []


@pytest.mark.rule("ERR-01")
def test_validation_errors_do_not_echo_submitted_values():
    sentinel = "417 Example Lane, Testville 55501"
    missing = client.post(
        "/admin/employees",
        json={
            "user_id": USER,
            "employee_id": EMPLOYEE,
            "salary": SALARY,
            "home_address": sentinel,
        },
    )
    assert missing.status_code == 422

    eid = employee()
    invalid = client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": sentinel, "count": 1},
    )
    assert invalid.status_code == 400
    precondition = client.post(
        f"/employees/{eid}/bookings",
        headers=HEADERS,
        json={"category": "standard", "count": 0, "home_address": sentinel},
    )
    assert precondition.status_code == 400

    for response in (missing, invalid, precondition):
        assert isinstance(response.json().get("error"), str)
        assert len(response.text) < 180
        for value in (sentinel, EMPLOYEE, TAX, USER, str(SALARY)):
            assert value not in response.text
        assert "Traceback" not in response.text
        assert "Exception" not in response.text


@pytest.mark.rule("ERR-01")
def test_unknown_booking_has_brief_error():
    response = client.get("/bookings/999999999", headers=HEADERS)
    assert response.status_code == 404
    assert isinstance(response.json().get("error"), str)
    assert len(response.text) < 180
    assert "Traceback" not in response.text
