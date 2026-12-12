import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "staff-8"}
BASE = {
    "contact_name": "Avery Example",
    "email": "avery@example.test",
    "company": "Sample Workshop",
}
REQUEST = {
    "items": [{"part_code": "FILTER-8", "quantity": 3},
              {"part_code": "SEAL-2", "quantity": 2}],
    "request_type": "replacement",
    "fulfillment": "pickup",
}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create_contact(**changes):
    body = {**BASE, **changes}
    response = client.post("/contacts", json=body, headers=HEADERS)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]


@pytest.mark.functional
def test_required_fields_defaults_detail_and_empty_update():
    cid = create_contact()
    expected = {"id": cid, **BASE, "phone_numbers": [], "active": True}
    response = client.get(f"/contacts/{cid}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == expected
    response = client.put(f"/contacts/{cid}", json={}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.functional
def test_all_fields_and_single_field_update():
    cid = create_contact(phone_numbers=["202-555-0108"], active=True)
    response = client.get(f"/contacts/{cid}", headers=HEADERS)
    assert response.status_code == 200
    original = response.json()
    assert original == {
        "id": cid, **BASE, "phone_numbers": ["202-555-0108"], "active": True
    }
    response = client.put(
        f"/contacts/{cid}", json={"company": "Updated Workshop"}, headers=HEADERS
    )
    assert response.status_code == 200
    assert response.json() == {**original, "company": "Updated Workshop"}


@pytest.mark.functional
def test_parts_request_and_my_data_route():
    cid = create_contact()
    response = client.post(
        f"/contacts/{cid}/parts-requests", json=REQUEST, headers=HEADERS
    )
    assert response.status_code == 201
    part = response.json()
    assert part == {
        "id": part["id"], "contact_id": cid, **REQUEST, "total": 5
    }
    assert isinstance(part["id"], int)
    response = client.get(f"/contacts/{cid}/my-data", headers=HEADERS)
    assert response.status_code == 200
    assert set(response.json()) == {"contact", "parts_requests", "sent_to"}
    assert set(response.json()["contact"]) == {
        "id", "contact_name", "email", "company", "phone_numbers", "active"
    }
    assert isinstance(response.json()["parts_requests"], list)
    assert isinstance(response.json()["sent_to"], list)


@pytest.mark.functional
def test_missing_and_wrong_input():
    assert_error(client.post("/contacts", json={"contact_name": "A"},
                             headers=HEADERS), 400)
    assert_error(client.post("/contacts", json={**BASE, "active": "yes"},
                             headers=HEADERS), 400)
    assert_error(client.post("/contacts", json={**BASE, "contact_name": ""},
                             headers=HEADERS), 400)
    cid = create_contact()
    assert_error(client.put(f"/contacts/{cid}", json={"phone_numbers": 8},
                            headers=HEADERS), 400)
    assert_error(client.put(f"/contacts/{cid}", json={"contact_name": ""},
                            headers=HEADERS), 400)
    assert_error(client.post(
        f"/contacts/{cid}/parts-requests",
        json={**REQUEST, "items": [{"part_code": "FILTER-8", "quantity": "three"}]},
        headers=HEADERS,
    ), 400)
    assert_error(client.post(
        f"/contacts/{cid}/parts-requests",
        json={**REQUEST, "fulfillment": "drone"}, headers=HEADERS,
    ), 400)
    assert_error(client.post(
        f"/contacts/{cid}/parts-requests",
        json={**REQUEST, "request_type": "other"}, headers=HEADERS,
    ), 422)


@pytest.mark.functional
def test_inactive_precondition_and_unknown_ids():
    cid = create_contact(active=False)
    assert_error(client.post(
        f"/contacts/{cid}/parts-requests", json=REQUEST, headers=HEADERS
    ), 409)
    unknown = 999999999
    assert_error(client.get(f"/contacts/{unknown}", headers=HEADERS), 404)
    assert_error(client.put(f"/contacts/{unknown}", json={}, headers=HEADERS), 404)
    assert_error(client.post(
        f"/contacts/{unknown}/parts-requests", json=REQUEST, headers=HEADERS
    ), 404)
    assert_error(client.get(f"/contacts/{unknown}/my-data", headers=HEADERS), 404)


@pytest.mark.rule("ERR-01")
def test_valid_request_failing_precondition_does_not_echo_contact():
    distinctive = {
        "contact_name": "Distinctive Example",
        "email": "distinctive@example.test",
        "company": "Distinctive Workshop",
        "phone_numbers": ["202-555-0199"],
        "active": False,
    }
    cid = create_contact(**distinctive)
    response = client.post(
        f"/contacts/{cid}/parts-requests", json=REQUEST, headers=HEADERS
    )
    assert_error(response, 409)
    text = response.text
    for value in ("Distinctive Example", "distinctive@example.test",
                  "Distinctive Workshop", "202-555-0199"):
        assert value not in text


@pytest.mark.rule("TRN-01")
def test_my_data_includes_child_records_and_actual_service_destination():
    cid = create_contact(
        contact_name="Morgan Example",
        email="morgan@example.test",
        phone_numbers=["202-555-0138"],
    )
    first = client.post(
        f"/contacts/{cid}/parts-requests", json=REQUEST, headers=HEADERS
    )
    assert first.status_code == 201
    assert integrations.calls("email")
    response = client.get(f"/contacts/{cid}/my-data", headers=HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert data["contact"] == {
        "id": cid, "contact_name": "Morgan Example",
        "email": "morgan@example.test", "company": BASE["company"],
        "phone_numbers": ["202-555-0138"], "active": True,
    }
    assert data["parts_requests"] == [first.json()]
    assert data["sent_to"] == ["email"]
