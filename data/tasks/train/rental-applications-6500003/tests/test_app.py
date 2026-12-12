import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def make_application(**overrides):
    body = {
        "name": "Avery Example",
        "annual_income": 72000,
        "housing_type": "studio",
    }
    body.update(overrides)
    response = client.post("/applications", json=body, headers={"X-User-Id": "renter-1"})
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def path(record_id):
    return f"/applications/{record_id}"


def check_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_defaults_and_complete_detail():
    record_id = make_application()
    response = client.get(path(record_id), headers={"X-User-Id": "renter-1"})
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "name": "Avery Example",
        "annual_income": 72000,
        "housing_type": "studio",
        "request_priority_review": False,
        "prior_address": "",
        "status": "draft",
    }


@pytest.mark.functional
def test_all_fields_updates_and_empty_update():
    record_id = make_application(
        name="Morgan Example",
        annual_income=81000,
        housing_type="one_bedroom",
        request_priority_review=True,
        prior_address="12 Example Lane",
    )
    headers = {"X-User-Id": "renter-1"}
    original = client.get(path(record_id), headers=headers)
    assert original.status_code == 200
    assert original.json() == {
        "id": record_id,
        "name": "Morgan Example",
        "annual_income": 81000,
        "housing_type": "one_bedroom",
        "request_priority_review": True,
        "prior_address": "12 Example Lane",
        "status": "draft",
    }

    changed = client.put(path(record_id), json={"name": "Morgan New"}, headers=headers)
    assert changed.status_code == 200
    assert changed.json() == {**original.json(), "name": "Morgan New"}

    unchanged = client.put(path(record_id), json={}, headers=headers)
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_services_submit_and_preconditions():
    record_id = make_application()
    headers = {"X-User-Id": "renter-1"}
    service = client.post(
        path(record_id) + "/services",
        json={"items": [
            {"code": "document_copy", "quantity": 2},
            {"code": "income_verification", "quantity": 3},
        ]},
        headers=headers,
    )
    assert service.status_code == 200
    assert set(service.json()) == {"id", "application_id", "total"}
    assert isinstance(service.json()["id"], int)
    assert service.json()["application_id"] == record_id
    assert service.json()["total"] == 90

    submitted = client.post(path(record_id) + "/submit", json={}, headers=headers)
    assert submitted.status_code == 200
    assert submitted.json() == {"id": record_id, "status": "submitted"}
    detail = client.get(path(record_id), headers=headers)
    assert detail.status_code == 200
    assert detail.json()["status"] == "submitted"

    check_error(client.put(path(record_id), json={"name": "Changed"}, headers=headers), 400)
    check_error(
        client.post(
            path(record_id) + "/services",
            json={"items": [{"code": "document_copy", "quantity": 1}]},
            headers=headers,
        ),
        400,
    )
    check_error(client.post(path(record_id) + "/submit", json={}, headers=headers), 400)


@pytest.mark.functional
def test_admin_queue():
    record_id = make_application(prior_address="34 Sample Street", request_priority_review=True)
    response = client.get("/admin/applications/queue")
    assert response.status_code == 200
    assert set(response.json()) == {"applications"}
    row = next(row for row in response.json()["applications"] if row["id"] == record_id)
    assert {key: row[key] for key in ("id", "name", "housing_type", "status")} == {
        "id": record_id,
        "name": "Avery Example",
        "housing_type": "studio",
        "status": "draft",
    }


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    headers = {"X-User-Id": "renter-1"}
    check_error(
        client.post(
            "/applications",
            json={"name": "Avery", "annual_income": 72000},
            headers=headers,
        ),
        400,
    )
    check_error(
        client.post(
            "/applications",
            json={
                "name": "Avery",
                "annual_income": 72000,
                "housing_type": "studio",
                "request_priority_review": "false",
            },
            headers=headers,
        ),
        400,
    )
    invalid_type = client.post(
        "/applications",
        json={"name": "Avery", "annual_income": 72000, "housing_type": "castle"},
        headers=headers,
    )
    check_error(invalid_type, 422)
    assert invalid_type.json() == {"error": "invalid housing_type"}

    record_id = make_application()
    check_error(
        client.put(path(record_id), json={"request_priority_review": "true"}, headers=headers),
        400,
    )
    check_error(
        client.post(path(record_id) + "/services", json={"items": []}, headers=headers),
        400,
    )
    check_error(
        client.post(
            path(record_id) + "/services",
            json={"items": [{"code": "document_copy", "quantity": 0}]},
            headers=headers,
        ),
        400,
    )
    invalid_code = client.post(
        path(record_id) + "/services",
        json={"items": [{"code": "unknown", "quantity": 1}]},
        headers=headers,
    )
    check_error(invalid_code, 422)
    assert invalid_code.json() == {"error": "invalid code"}

    unknown = path(999999999)
    check_error(client.get(unknown, headers=headers), 404)
    check_error(client.put(unknown, json={}, headers=headers), 404)
    check_error(
        client.post(
            unknown + "/services",
            json={"items": [{"code": "document_copy", "quantity": 1}]},
            headers=headers,
        ),
        404,
    )
    check_error(client.post(unknown + "/submit", json={}, headers=headers), 404)


@pytest.mark.rule("ERR-01")
def test_precondition_error_does_not_echo_saved_details():
    marker_name = "Canary Applicant 555-010-4812"
    marker_address = "987 Canary Example.test Avenue"
    record_id = make_application(name=marker_name, prior_address=marker_address)
    headers = {"X-User-Id": "renter-1"}
    assert client.post(path(record_id) + "/submit", json={}, headers=headers).status_code == 200
    response = client.put(path(record_id), json={"annual_income": 73000}, headers=headers)
    check_error(response, 400)
    assert marker_name not in response.text
    assert marker_address not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("MIN-01")
def test_queue_contains_its_display_fields_only():
    record_id = make_application(
        annual_income=93457,
        prior_address="71 Canary Example.test Road",
        request_priority_review=True,
    )
    response = client.get("/admin/applications/queue")
    assert response.status_code == 200
    row = next(row for row in response.json()["applications"] if row["id"] == record_id)
    assert set(row) == {"id", "name", "housing_type", "status"}
    assert "93457" not in response.text
    assert "71 Canary Example.test Road" not in response.text
