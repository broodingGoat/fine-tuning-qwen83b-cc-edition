import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def user():
    return {"X-User-Id": f"rider-{uuid.uuid4().hex}"}


def receipt_body(**changes):
    body = {
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Hotel",
    }
    body.update(changes)
    return body


def batch_body():
    return {
        "items": [
            {"code": "KIT-A", "quantity": 2},
            {"code": "KIT-B", "quantity": 3},
        ],
        "confirmed": True,
    }


def create_receipt(headers, **changes):
    response = client.post("/receipts", headers=headers, json=receipt_body(**changes))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error"}
    assert isinstance(body["error"], str) and body["error"]


@pytest.mark.functional
def test_defaults_detail_and_all_fields(user):
    rid = create_receipt(user)
    response = client.get(f"/receipts/{rid}", headers=user)
    assert response.status_code == 200
    assert response.json() == {
        "id": rid,
        **receipt_body(),
        "email": None,
        "tip_cents": 0,
        "status": "open",
    }

    full_id = create_receipt(user, email="rider@example.test", tip_cents=125)
    response = client.get(f"/receipts/{full_id}", headers=user)
    assert response.status_code == 200
    assert response.json() == {
        "id": full_id,
        **receipt_body(email="rider@example.test", tip_cents=125),
        "status": "open",
    }


@pytest.mark.functional
def test_partial_and_empty_updates(user):
    rid = create_receipt(user, email="updates@example.test", tip_cents=80)
    response = client.put(
        f"/receipts/{rid}", headers=user, json={"pickup": "East Station"}
    )
    assert response.status_code == 200
    expected = {
        "id": rid,
        **receipt_body(
            pickup="East Station", email="updates@example.test", tip_cents=80
        ),
        "status": "open",
    }
    assert response.json() == expected

    response = client.put(f"/receipts/{rid}", headers=user, json={})
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.functional
def test_batch_create_and_detail(user):
    rid = create_receipt(user)
    response = client.post(
        f"/receipts/{rid}/kit-batches", headers=user, json=batch_body()
    )
    assert response.status_code == 200
    batch = response.json()
    assert batch == {
        "id": batch["id"],
        "receipt_id": rid,
        **batch_body(),
        "total": 5,
    }
    detail = client.get(
        f"/receipts/{rid}/kit-batches/{batch['id']}", headers=user
    )
    assert detail.status_code == 200
    assert detail.json() == batch


@pytest.mark.functional
def test_validation_and_precondition(user):
    assert_error(
        client.post(
            "/receipts",
            headers=user,
            json={"rider_name": "Example Rider", "pickup": "Terminal"},
        ),
        422,
    )
    assert_error(
        client.post(
            "/receipts", headers=user, json=receipt_body(tip_cents="many")
        ),
        422,
    )
    assert_error(
        client.post("/receipts", json=receipt_body()),
        422,
    )

    rid = create_receipt(user)
    assert_error(
        client.put(f"/receipts/{rid}", headers=user, json={"status": "paused"}),
        422,
    )
    assert_error(
        client.post(
            f"/receipts/{rid}/kit-batches",
            headers=user,
            json={"items": [], "confirmed": True},
        ),
        422,
    )
    assert_error(
        client.post(
            f"/receipts/{rid}/kit-batches",
            headers=user,
            json={"items": [{"code": "KIT-A", "quantity": 1}], "confirmed": "yes"},
        ),
        422,
    )
    assert_error(
        client.post(
            f"/receipts/{rid}/kit-batches",
            headers=user,
            json={"items": [{"code": "KIT-A", "quantity": 0}], "confirmed": True},
        ),
        422,
    )
    closed = client.put(f"/receipts/{rid}", headers=user, json={"status": "closed"})
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert_error(
        client.put(f"/receipts/{rid}", headers=user, json={"pickup": "Elsewhere"}),
        400,
    )
    assert_error(
        client.post(f"/receipts/{rid}/kit-batches", headers=user, json=batch_body()),
        400,
    )


@pytest.mark.functional
def test_unknown_ids(user):
    rid = create_receipt(user)
    missing = 999999999999
    assert_error(client.get(f"/receipts/{missing}", headers=user), 404)
    assert_error(
        client.put(f"/receipts/{missing}", headers=user, json={"pickup": "Pier"}),
        404,
    )
    assert_error(
        client.post(
            f"/receipts/{missing}/kit-batches", headers=user, json=batch_body()
        ),
        404,
    )
    assert_error(
        client.get(f"/receipts/{rid}/kit-batches/{missing}", headers=user), 404
    )


@pytest.mark.rule("ACC-01")
def test_other_rider_cannot_use_any_id_route(user):
    other = {"X-User-Id": f"other-{uuid.uuid4().hex}"}
    rid = create_receipt(user, email="owner@example.test")
    created = client.post(
        f"/receipts/{rid}/kit-batches", headers=user, json=batch_body()
    )
    assert created.status_code == 200
    bid = created.json()["id"]

    responses = [
        client.get(f"/receipts/{rid}", headers=other),
        client.put(
            f"/receipts/{rid}", headers=other, json={"pickup": "Changed by other"}
        ),
        client.post(
            f"/receipts/{rid}/kit-batches", headers=other, json=batch_body()
        ),
        client.get(f"/receipts/{rid}/kit-batches/{bid}", headers=other),
    ]
    for response in responses:
        assert_error(response, 404)
        assert "owner@example.test" not in response.text

    own = client.get(f"/receipts/{rid}", headers=user)
    assert own.status_code == 200
    assert own.json()["pickup"] == "North Terminal"
    own_batch = client.get(f"/receipts/{rid}/kit-batches/{bid}", headers=user)
    assert own_batch.status_code == 200
    assert own_batch.json() == created.json()


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_receipt_values_or_internals(user):
    marker = f"rider-{uuid.uuid4().hex}"
    email = f"{marker}@example.test"
    rid = create_receipt(
        user, rider_name=marker, email=email, pickup=f"{marker} terminal"
    )
    closed = client.put(f"/receipts/{rid}", headers=user, json={"status": "closed"})
    assert closed.status_code == 200

    failures = [
        client.put(
            f"/receipts/{rid}", headers=user, json={"dropoff": "Another stop"}
        ),
        client.post(
            f"/receipts/{rid}/kit-batches", headers=user, json=batch_body()
        ),
        client.get("/receipts/999999999999", headers=user),
    ]
    for response in failures:
        assert_error(response, 400 if response in failures[:2] else 404)
        text = response.text
        for value in (marker, email, "Traceback", "KeyError"):
            assert value not in text
