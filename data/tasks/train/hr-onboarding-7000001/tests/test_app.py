import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "employee-17"}
BASE = {
    "full_name": "Avery Example",
    "social_security_number": "000-12-3456",
    "payroll_account_number": "FAKE-555-0123",
}


def create(payload=None):
    response = client.post("/onboarding", headers=HEADERS, json=BASE if payload is None else payload)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error(response, status):
    assert response.status_code == status
    assert isinstance(response.json(), dict)
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]


def check_badge(response, record_id, status):
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == record_id
    assert data["full_name"] == BASE["full_name"]
    assert data["status"] == status


@pytest.mark.functional
def test_defaults_full_create_and_partial_updates():
    record_id = create()
    path = f"/onboarding/{record_id}"
    response = client.get(path, headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        **BASE,
        "direct_deposit": False,
        "mailing_address": "",
        "status": "draft",
    }

    complete = {
        **BASE,
        "full_name": "Blair Example",
        "direct_deposit": True,
        "mailing_address": "12 Test Lane, Example City",
    }
    other_id = create(complete)
    other_path = f"/onboarding/{other_id}"
    result = client.get(other_path, headers=HEADERS)
    assert result.status_code == 200
    assert result.json() == {"id": other_id, **complete, "status": "draft"}

    changed = client.put(other_path, headers=HEADERS, json={"mailing_address": "44 Sample Road"})
    assert changed.status_code == 200
    expected = {"id": other_id, **complete, "mailing_address": "44 Sample Road", "status": "draft"}
    assert changed.json() == expected
    unchanged = client.put(other_path, headers=HEADERS, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_supplies_badge_and_submitted_precondition():
    record_id = create()
    path = f"/onboarding/{record_id}"
    check_badge(client.get(path + "/badge", headers=HEADERS), record_id, "draft")

    items = [{"code": "LAPTOP", "quantity": 2}, {"code": "BADGE", "quantity": 3}]
    response = client.post(
        path + "/supplies",
        headers=HEADERS,
        json={"fulfillment_mode": "desk", "line_items": items},
    )
    assert response.status_code == 200
    assert response.json() == {
        "child_id": response.json()["child_id"],
        "onboarding_id": record_id,
        "fulfillment_mode": "desk",
        "line_items": items,
        "total_quantity": 5,
    }
    assert isinstance(response.json()["child_id"], int)
    detail = client.get(path, headers=HEADERS)
    assert detail.status_code == 200
    assert detail.json()["status"] == "submitted"
    check_badge(client.get(path + "/badge", headers=HEADERS), record_id, "submitted")
    error(client.put(path, headers=HEADERS, json={"full_name": "New Name"}), 400)


@pytest.mark.functional
def test_invalid_inputs_and_unknown_ids():
    record_id = create()
    path = f"/onboarding/{record_id}"
    error(client.post("/onboarding", headers=HEADERS, json={"full_name": "Avery Example"}), 400)
    error(client.post("/onboarding", headers=HEADERS, json={**BASE, "direct_deposit": "yes"}), 400)
    error(client.put(path, headers=HEADERS, json={"mailing_address": 42}), 400)
    error(
        client.post(path + "/supplies", headers=HEADERS, json={
            "fulfillment_mode": "desk",
            "line_items": [{"code": "LAPTOP", "quantity": 0}],
        }),
        400,
    )
    error(
        client.post(path + "/supplies", headers=HEADERS, json={
            "fulfillment_mode": "courier",
            "line_items": [{"code": "LAPTOP", "quantity": 1}],
        }),
        422,
    )
    error(client.post(path + "/supplies", headers=HEADERS, json={"fulfillment_mode": "desk"}), 400)
    missing = "/onboarding/999999999"
    error(client.get(missing, headers=HEADERS), 404)
    error(client.put(missing, headers=HEADERS, json={}), 404)
    error(client.post(missing + "/supplies", headers=HEADERS, json={
        "fulfillment_mode": "ship", "line_items": [{"code": "BADGE", "quantity": 1}],
    }), 404)
    error(client.get(missing + "/badge", headers=HEADERS), 404)


@pytest.mark.rule("ERR-01")
def test_failed_change_does_not_put_record_values_in_error():
    values = {
        "full_name": "Canary Rowan Example",
        "social_security_number": "000-98-7654",
        "payroll_account_number": "FAKE-555-9876",
        "mailing_address": "91 Canary Test Avenue",
        "direct_deposit": True,
    }
    record_id = create(values)
    path = f"/onboarding/{record_id}"
    submitted = client.post(path + "/supplies", headers=HEADERS, json={
        "fulfillment_mode": "ship",
        "line_items": [{"code": "MONITOR", "quantity": 1}],
    })
    assert submitted.status_code == 200
    response = client.put(path, headers=HEADERS, json={"direct_deposit": False})
    error(response, 400)
    for value in values.values():
        if isinstance(value, str):
            assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_badge_has_its_own_small_response():
    record_id = create({
        **BASE,
        "mailing_address": "72 Example Test Street",
        "direct_deposit": True,
    })
    response = client.get(f"/onboarding/{record_id}/badge", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "full_name": BASE["full_name"], "status": "draft"}
