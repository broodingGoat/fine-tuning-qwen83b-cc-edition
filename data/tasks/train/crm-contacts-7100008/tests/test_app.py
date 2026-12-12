import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
_counter = 0


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    global _counter
    _counter += 1
    body = {"name": f"Example {_counter}", "email": f"contact{_counter}@example.test"}
    body.update(changes)
    response = client.post("/contacts", headers={"X-User-Id": "staff-a"}, json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], body


def url(contact_id):
    return f"/contacts/{contact_id}"


HEADERS = {"X-User-Id": "staff-a"}


def error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_create_defaults_and_detail():
    contact_id, body = create()
    response = client.get(url(contact_id), headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": contact_id, "owner_id": "staff-a",
        "name": body["name"], "email": body["email"],
        "tags": [], "active": True, "stage": "lead",
    }


@pytest.mark.functional
def test_create_all_fields_and_single_field_update():
    contact_id, body = create(tags=["trade", "local"], active=True)
    initial = client.get(url(contact_id), headers=HEADERS)
    assert initial.status_code == 200
    assert initial.json()["tags"] == ["trade", "local"]
    assert initial.json()["active"] is True
    changed = client.put(url(contact_id), headers=HEADERS, json={"stage": "customer"})
    assert changed.status_code == 200
    assert changed.json() == {**initial.json(), "stage": "customer"}
    empty = client.put(url(contact_id), headers=HEADERS, json={})
    assert empty.status_code == 200
    assert empty.json() == changed.json()


@pytest.mark.functional
def test_parts_total_and_data_route_success():
    contact_id, _ = create()
    items = [{"code": "FILTER", "quantity": 2}, {"code": "BELT", "quantity": 3}]
    made = client.post(url(contact_id) + "/parts-requests",
                       headers=HEADERS, json={"items": items})
    assert made.status_code == 200
    assert made.json() == {
        "id": made.json()["id"], "contact_id": contact_id,
        "items": items, "total": 5,
    }
    data = client.get(url(contact_id) + "/my-data", headers=HEADERS)
    assert data.status_code == 200
    assert set(data.json()) == {"contact", "parts_requests", "sent_to"}
    assert data.json()["contact"]["id"] == contact_id


@pytest.mark.functional
def test_unknown_ids_and_header():
    for method, path, body in [
        ("get", "/contacts/99999999", None),
        ("put", "/contacts/99999999", {"name": "Other"}),
        ("post", "/contacts/99999999/parts-requests",
         {"items": [{"code": "A", "quantity": 1}]}),
        ("get", "/contacts/99999999/my-data", None),
    ]:
        response = getattr(client, method)(path, headers=HEADERS, **(
            {"json": body} if body is not None else {}))
        error(response, 404)
    error(client.post("/contacts", json={"name": "A", "email": "a@example.test"}), 422)


@pytest.mark.functional
def test_invalid_inputs_and_inactive_precondition():
    error(client.post("/contacts", headers=HEADERS, json={"name": "Missing email"}), 422)
    error(client.post("/contacts", headers=HEADERS,
                      json={"name": ["Wrong"], "email": "a@example.test"}), 422)
    error(client.post("/contacts", headers=HEADERS,
                      json={"name": "A", "email": "a@example.test", "active": "yes"}), 422)
    contact_id, _ = create()
    error(client.put(url(contact_id), headers=HEADERS, json={"tags": "not a list"}), 422)
    error(client.put(url(contact_id), headers=HEADERS, json={"stage": "paused"}), 422)
    error(client.post(url(contact_id) + "/parts-requests",
                      headers=HEADERS, json={}), 422)
    error(client.post(url(contact_id) + "/parts-requests", headers=HEADERS,
                      json={"items": [{"code": "A", "quantity": "two"}]}), 422)
    error(client.post(url(contact_id) + "/parts-requests", headers=HEADERS,
                      json={"items": [{"code": "A", "quantity": 0}]}), 422)
    updated = client.put(url(contact_id), headers=HEADERS, json={"active": False})
    assert updated.status_code == 200
    error(client.post(url(contact_id) + "/parts-requests", headers=HEADERS,
                      json={"items": [{"code": "A", "quantity": 1}]}), 409)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_repeat_submitted_values_or_internals():
    contact_id, _ = create()
    canaries = [
        "private.person@example.test",
        "555-0198-7654",
        "INTERNAL-TRACE-4826",
    ]
    responses = [
        client.post("/contacts", headers=HEADERS,
                    json={"name": {"value": canaries[0]}, "email": canaries[1]}),
        client.put(url(contact_id), headers=HEADERS,
                   json={"stage": canaries[2]}),
        client.post(url(contact_id) + "/parts-requests", headers=HEADERS,
                    json={"items": [{"code": canaries[1], "quantity": 0}]}),
    ]
    for response in responses:
        error(response, 422)
        text = response.text
        assert not any(value in text for value in canaries)
        assert "Traceback" not in text and "Exception" not in text


@pytest.mark.rule("ERR-01")
def test_unknown_contact_error_is_brief():
    response = client.get("/contacts/987654321", headers=HEADERS)
    error(response, 404)
    assert len(response.json()["error"]) < 100


@pytest.mark.rule("TRN-01")
def test_my_data_includes_every_parts_request_and_actual_service():
    contact_id, body = create(tags=["trade"])
    first_items = [{"code": "PUMP", "quantity": 2}]
    second_items = [{"code": "SEAL", "quantity": 4}]
    first = client.post(url(contact_id) + "/parts-requests",
                        headers=HEADERS, json={"items": first_items})
    second = client.post(url(contact_id) + "/parts-requests",
                         headers=HEADERS, json={"items": second_items})
    assert first.status_code == second.status_code == 200
    assert len(integrations.calls("analytics")) == 2
    changed = client.put(url(contact_id), headers=HEADERS,
                         json={"email": "updated@example.test"})
    assert changed.status_code == 200
    response = client.get(url(contact_id) + "/my-data", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["contact"] == changed.json()
    assert response.json()["parts_requests"] == [first.json(), second.json()]
    assert response.json()["sent_to"] == ["analytics"]


@pytest.mark.rule("TRN-01")
def test_my_data_before_any_transfer():
    contact_id, _ = create()
    response = client.get(url(contact_id) + "/my-data", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["contact"] == client.get(url(contact_id), headers=HEADERS).json()
    assert response.json()["parts_requests"] == []
    assert response.json()["sent_to"] == []
