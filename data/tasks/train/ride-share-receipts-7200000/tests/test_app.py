import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers():
    return {"X-User-Id": "rider-a"}


def create(**changes):
    payload = {
        "rider_name": "Example Rider",
        "pickup": "North terminal",
        "dropoff": "Market square",
    }
    payload.update(changes)
    return client.post("/receipts", json=payload, headers=headers())


def supplies(rid, items=None):
    if items is None:
        items = [
            {"item_code": "water", "quantity": 2},
            {"item_code": "snack", "quantity": 3},
        ]
    return client.post(
        f"/receipts/{rid}/supplies", json={"items": items}, headers=headers()
    )


def error_shape(response):
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_create_defaults_and_full_create():
    first = create()
    assert first.status_code == 201
    rid = first.json()["id"]
    assert set(first.json()) == {"id"}
    detail = client.get(f"/receipts/{rid}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == {
        "id": rid,
        "owner_id": "rider-a",
        "rider_name": "Example Rider",
        "pickup": "North terminal",
        "dropoff": "Market square",
        "round_trip": False,
        "receipt_email": "",
    }

    second = create(round_trip=True, receipt_email="rider@example.test")
    assert second.status_code == 201
    shown = client.get(f"/receipts/{second.json()['id']}", headers=headers())
    assert shown.status_code == 200
    assert shown.json() == {
        "id": second.json()["id"],
        "owner_id": "rider-a",
        "rider_name": "Example Rider",
        "pickup": "North terminal",
        "dropoff": "Market square",
        "round_trip": True,
        "receipt_email": "rider@example.test",
    }


@pytest.mark.functional
def test_partial_and_empty_updates_and_lock():
    rid = create(round_trip=True, receipt_email="one@example.test").json()["id"]
    changed = client.put(
        f"/receipts/{rid}", json={"pickup": "West station"}, headers=headers()
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": rid,
        "owner_id": "rider-a",
        "rider_name": "Example Rider",
        "pickup": "West station",
        "dropoff": "Market square",
        "round_trip": True,
        "receipt_email": "one@example.test",
    }
    unchanged = client.put(f"/receipts/{rid}", json={}, headers=headers())
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()

    order = supplies(rid)
    assert order.status_code == 201
    assert order.json()["receipt_id"] == rid
    assert order.json()["total_quantity"] == 5
    assert set(order.json()) == {"id", "receipt_id", "total_quantity"}
    locked = client.put(
        f"/receipts/{rid}", json={"pickup": "Another station"}, headers=headers()
    )
    assert locked.status_code == 409
    error_shape(locked)


@pytest.mark.functional
def test_data_route_and_confirmation():
    rid = create(receipt_email="mailbox@example.test").json()["id"]
    before = client.get(f"/receipts/{rid}/data", headers=headers())
    assert before.status_code == 200
    assert before.json()["supplies"] == []
    assert before.json()["sent_to"] == []

    order = supplies(rid, [{"item_code": "charger", "quantity": 4}])
    assert order.status_code == 201
    overview = client.get(f"/receipts/{rid}/data", headers=headers())
    assert overview.status_code == 200
    assert overview.json()["receipt"]["id"] == rid
    assert overview.json()["supplies"] == [{
        "id": order.json()["id"],
        "receipt_id": rid,
        "items": [{"item_code": "charger", "quantity": 4}],
        "total_quantity": 4,
    }]
    assert overview.json()["sent_to"] == ["email"]
    assert len(integrations.calls("email")) == 1
    sent = integrations.calls("email")[0]
    assert sent["to"] == "mailbox@example.test"
    assert sent["subject"] == "Supplies request received"
    assert str(order.json()["id"]) in sent["body"]
    assert "4" in sent["body"]


@pytest.mark.functional
def test_unknown_and_bad_inputs():
    for path in ("/receipts/999999", "/receipts/999999/data"):
        response = client.get(path, headers=headers())
        assert response.status_code == 404
        error_shape(response)
    for method, path, payload in (
        (client.put, "/receipts/999999", {}),
        (client.post, "/receipts/999999/supplies", {
            "items": [{"item_code": "water", "quantity": 1}]
        }),
    ):
        response = method(path, json=payload, headers=headers())
        assert response.status_code == 404
        error_shape(response)

    for payload in (
        {"rider_name": "A", "pickup": "Here"},
        {"rider_name": "A", "pickup": "Here", "dropoff": "There",
         "round_trip": "false"},
    ):
        response = client.post("/receipts", json=payload, headers=headers())
        assert response.status_code == 400
        error_shape(response)

    rid = create().json()["id"]
    invalid_update = client.put(
        f"/receipts/{rid}", json={"round_trip": "yes"}, headers=headers()
    )
    assert invalid_update.status_code == 400
    error_shape(invalid_update)

    for payload in (
        {},
        {"items": []},
        {"items": [{"item_code": "water", "quantity": "2"}]},
        {"items": [{"item_code": "water", "quantity": 0}]},
    ):
        response = client.post(
            f"/receipts/{rid}/supplies", json=payload, headers=headers()
        )
        assert response.status_code == 400
        error_shape(response)
    invalid_code = supplies(rid, [{"item_code": "blanket", "quantity": 1}])
    assert invalid_code.status_code == 422
    assert invalid_code.json() == {"error": "invalid item_code"}

    no_header = client.get(f"/receipts/{rid}")
    assert no_header.status_code == 400
    error_shape(no_header)


@pytest.mark.rule("ERR-01")
def test_locked_error_does_not_disclose_saved_values():
    canary = "distinctive-rider@example.test"
    rid = create(
        rider_name="Unusual Rider Name",
        receipt_email=canary,
    ).json()["id"]
    assert supplies(rid).status_code == 201
    response = client.put(
        f"/receipts/{rid}", json={"pickup": "East terminal"}, headers=headers()
    )
    assert response.status_code == 409
    error_shape(response)
    text = response.text.lower()
    assert canary not in text
    assert "unusual rider name" not in text
    assert "traceback" not in text


@pytest.mark.rule("TRN-01")
def test_data_route_accounts_for_all_children_and_delivery():
    rid = create(receipt_email="delivery@example.test").json()["id"]
    first = supplies(rid, [{"item_code": "water", "quantity": 2}])
    second = supplies(rid, [{"item_code": "snack", "quantity": 7}])
    assert first.status_code == second.status_code == 201
    assert len(integrations.calls("email")) == 2

    response = client.get(f"/receipts/{rid}/data", headers=headers())
    assert response.status_code == 200
    data = response.json()
    assert data["receipt"]["receipt_email"] == "delivery@example.test"
    assert data["supplies"] == [
        {
            "id": first.json()["id"],
            "receipt_id": rid,
            "items": [{"item_code": "water", "quantity": 2}],
            "total_quantity": 2,
        },
        {
            "id": second.json()["id"],
            "receipt_id": rid,
            "items": [{"item_code": "snack", "quantity": 7}],
            "total_quantity": 7,
        },
    ]
    assert "email" in data["sent_to"]
