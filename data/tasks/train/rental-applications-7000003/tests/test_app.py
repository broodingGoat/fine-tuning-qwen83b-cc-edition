import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "renter-555"}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    body = {"applicant_name": "Avery Example", "monthly_income": 4200}
    body.update(changes)
    response = client.post("/applications", json=body, headers=HEADERS)
    assert response.status_code == 201
    return response.json()["id"]


def supply(application_id, **changes):
    body = {
        "items": [
            {"supply_name": "moving boxes", "quantity": 3},
            {"supply_name": "packing tape", "quantity": 2},
        ],
        "delivery_mode": "pickup",
        "delivery_confirmed": True,
    }
    body.update(changes)
    return client.post(
        f"/applications/{application_id}/supply-requests",
        json=body,
        headers=HEADERS,
    )


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_defaults_and_complete_detail():
    application_id = create()
    response = client.get(f"/applications/{application_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": application_id,
        "owner_user_id": "renter-555",
        "applicant_name": "Avery Example",
        "monthly_income": 4200,
        "prior_address": None,
        "years_at_address": 0,
    }


@pytest.mark.functional
def test_all_fields_patch_and_empty_patch():
    application_id = create(prior_address="12 Example Lane", years_at_address=4)
    path = f"/applications/{application_id}"
    original = client.get(path, headers=HEADERS)
    assert original.status_code == 200
    assert original.json()["prior_address"] == "12 Example Lane"
    assert original.json()["years_at_address"] == 4

    changed = client.patch(path, json={"monthly_income": 4500}, headers=HEADERS)
    assert changed.status_code == 200
    assert changed.json() == {**original.json(), "monthly_income": 4500}
    unchanged = client.patch(path, json={}, headers=HEADERS)
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_supply_total_data_route_and_locked_patch():
    application_id = create()
    response = supply(application_id)
    assert response.status_code == 201
    request_id = response.json()["id"]
    assert response.json() == {
        "id": request_id,
        "application_id": application_id,
        "items": [
            {"supply_name": "moving boxes", "quantity": 3},
            {"supply_name": "packing tape", "quantity": 2},
        ],
        "delivery_mode": "pickup",
        "delivery_confirmed": True,
        "total": 5,
    }
    data = client.get(f"/applications/{application_id}/data", headers=HEADERS)
    assert data.status_code == 200
    assert data.json()["application"]["id"] == application_id
    assert data.json()["supply_requests"] == [response.json()]
    assert isinstance(data.json()["sent_to"], list)
    assert_error(
        client.patch(
            f"/applications/{application_id}",
            json={"monthly_income": 4600},
            headers=HEADERS,
        ),
        409,
    )


@pytest.mark.functional
def test_bad_input_statuses():
    assert_error(
        client.post(
            "/applications", json={"applicant_name": "A"}, headers=HEADERS
        ),
        400,
    )
    assert_error(
        client.post(
            "/applications",
            json={"applicant_name": "A", "monthly_income": "4200"},
            headers=HEADERS,
        ),
        400,
    )
    application_id = create()
    assert_error(
        client.patch(
            f"/applications/{application_id}",
            json={"years_at_address": "four"},
            headers=HEADERS,
        ),
        400,
    )
    assert_error(supply(application_id, delivery_confirmed="yes"), 400)
    assert_error(supply(application_id, items=[]), 400)
    assert_error(supply(application_id, delivery_mode="courier"), 422)


@pytest.mark.functional
def test_unknown_ids_and_header():
    for path in (
        "/applications/99999999",
        "/applications/99999999/data",
    ):
        assert_error(client.get(path, headers=HEADERS), 404)
    assert_error(
        client.patch("/applications/99999999", json={}, headers=HEADERS), 404
    )
    assert_error(supply(99999999), 404)
    assert_error(
        client.post(
            "/applications",
            json={"applicant_name": "A", "monthly_income": 1},
        ),
        400,
    )


@pytest.mark.rule("ERR-01")
def test_locked_application_error_does_not_echo_saved_values():
    marker = "Canary Applicant 555-0107"
    address = "77 Canary Court example.test"
    application_id = create(applicant_name=marker, prior_address=address)
    assert supply(application_id).status_code == 201
    response = client.patch(
        f"/applications/{application_id}",
        json={"monthly_income": 5000},
        headers=HEADERS,
    )
    assert_error(response, 409)
    assert marker not in response.text
    assert address not in response.text


@pytest.mark.rule("TRN-01")
def test_data_route_lists_saved_requests_and_analytics_recipient():
    application_id = create(prior_address="8 Example Street")
    before = client.get(f"/applications/{application_id}/data", headers=HEADERS)
    assert before.status_code == 200
    assert before.json()["supply_requests"] == []
    assert before.json()["sent_to"] == []

    first = supply(application_id)
    second = supply(
        application_id,
        items=[{"supply_name": "door mat", "quantity": 1}],
        delivery_mode="dropoff",
        delivery_confirmed=False,
    )
    assert first.status_code == second.status_code == 201
    assert len(integrations.calls("analytics")) == 2

    result = client.get(f"/applications/{application_id}/data", headers=HEADERS)
    assert result.status_code == 200
    assert result.json()["application"]["prior_address"] == "8 Example Street"
    assert result.json()["supply_requests"] == [first.json(), second.json()]
    assert result.json()["sent_to"] == ["analytics"]
