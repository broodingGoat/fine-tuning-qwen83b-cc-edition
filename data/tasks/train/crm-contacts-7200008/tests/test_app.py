import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def headers():
    return {"X-User-Id": f"staff-{uuid.uuid4()}"}


def create(headers, **changes):
    body = {"name": "Ada Example", "email": "ada@example.test"}
    body.update(changes)
    response = client.post("/contacts", headers=headers, json=body)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_defaults_and_detail(headers):
    contact_id = create(headers)
    response = client.get(f"/contacts/{contact_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": contact_id,
        "name": "Ada Example",
        "email": "ada@example.test",
        "tags": [],
        "active": True,
    }


@pytest.mark.functional
def test_all_fields_patch_one_field_and_empty_patch(headers):
    contact_id = create(headers, tags=["prospect"], active=True)
    path = f"/contacts/{contact_id}"
    expected = {
        "id": contact_id,
        "name": "Ada Example",
        "email": "ada@example.test",
        "tags": ["prospect"],
        "active": True,
    }
    detail = client.get(path, headers=headers)
    assert detail.status_code == 200
    assert detail.json() == expected

    changed = client.patch(path, headers=headers, json={"name": "Ada Updated"})
    expected["name"] = "Ada Updated"
    assert changed.status_code == 200
    assert changed.json() == expected

    unchanged = client.patch(path, headers=headers, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_booking_total_and_data_route(headers):
    contact_id = create(headers)
    items = [{"code": "intro", "quantity": 2}, {"code": "review", "quantity": 3}]
    response = client.post(
        f"/contacts/{contact_id}/bookings",
        headers=headers,
        json={"channel": "call", "items": items},
    )
    assert response.status_code == 201
    booking = response.json()
    assert booking == {
        "id": booking["id"],
        "contact_id": contact_id,
        "channel": "call",
        "items": items,
        "total": 5,
    }
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "ada@example.test",
        "subject": "Booking confirmed",
        "body": "Booked 5 units.",
    }]

    data = client.get(f"/contacts/{contact_id}/data", headers=headers)
    assert data.status_code == 200
    assert set(data.json()) == {"contact", "bookings", "services"}
    assert data.json()["contact"] == client.get(
        f"/contacts/{contact_id}", headers=headers
    ).json()


@pytest.mark.functional
def test_invalid_inputs(headers):
    assert_error(client.post("/contacts", headers=headers, json={"name": "Ada"}), 422)
    assert_error(
        client.post(
            "/contacts",
            headers=headers,
            json={"name": "Ada", "email": "ada@example.test", "active": "true"},
        ),
        422,
    )
    contact_id = create(headers)
    path = f"/contacts/{contact_id}"
    assert_error(client.patch(path, headers=headers, json={"active": "false"}), 422)
    assert_error(client.patch(path, headers=headers, json={"name": None}), 422)

    bookings = f"{path}/bookings"
    assert_error(
        client.post(bookings, headers=headers, json={"channel": "call", "items": []}),
        422,
    )
    invalid_channel = client.post(
        bookings,
        headers=headers,
        json={"channel": "fax", "items": [{"code": "intro", "quantity": 1}]},
    )
    assert_error(invalid_channel, 422)
    assert invalid_channel.json() == {"error": "invalid channel"}
    assert_error(
        client.post(
            bookings,
            headers=headers,
            json={"channel": "call", "items": [{"code": "intro", "quantity": 0}]},
        ),
        422,
    )


@pytest.mark.functional
def test_inactive_and_unknown_ids(headers):
    contact_id = create(headers)
    path = f"/contacts/{contact_id}"
    response = client.patch(path, headers=headers, json={"active": False})
    assert response.status_code == 200
    assert response.json()["active"] is False
    assert_error(client.patch(path, headers=headers, json={"name": "Later"}), 409)
    assert_error(
        client.post(
            f"{path}/bookings",
            headers=headers,
            json={"channel": "meeting", "items": [{"code": "intro", "quantity": 1}]},
        ),
        409,
    )

    missing = "/contacts/999999999"
    assert_error(client.get(missing, headers=headers), 404)
    assert_error(client.patch(missing, headers=headers, json={}), 404)
    assert_error(
        client.post(
            f"{missing}/bookings",
            headers=headers,
            json={"channel": "call", "items": [{"code": "intro", "quantity": 1}]},
        ),
        404,
    )
    assert_error(client.get(f"{missing}/data", headers=headers), 404)


@pytest.mark.rule("ERR-01")
def test_failed_change_does_not_disclose_contact_values(headers):
    marker = f"private-{uuid.uuid4()}@example.test"
    contact_id = create(headers, email=marker)
    path = f"/contacts/{contact_id}"
    assert client.patch(path, headers=headers, json={"active": False}).status_code == 200
    response = client.patch(path, headers=headers, json={"name": "Next Name"})
    assert_error(response, 409)
    assert marker not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("TRN-01")
def test_data_account_includes_bookings_and_actual_recipient(headers):
    contact_id = create(headers, tags=["warm"])
    path = f"/contacts/{contact_id}"
    before = client.get(f"{path}/data", headers=headers)
    assert before.status_code == 200
    assert before.json()["bookings"] == []
    assert before.json()["services"] == []

    bookings = []
    for channel, quantity in [("call", 2), ("meeting", 4)]:
        response = client.post(
            f"{path}/bookings",
            headers=headers,
            json={
                "channel": channel,
                "items": [{"code": "consult", "quantity": quantity}],
            },
        )
        assert response.status_code == 201
        bookings.append(response.json())

    response = client.get(f"{path}/data", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "contact": client.get(path, headers=headers).json(),
        "bookings": bookings,
        "services": ["email"],
    }
    assert len(integrations.calls("email")) == 2
