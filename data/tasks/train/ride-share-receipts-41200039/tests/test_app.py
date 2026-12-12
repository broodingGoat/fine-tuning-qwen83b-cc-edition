import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def unique():
    return uuid.uuid4().hex


def headers(user=None):
    return {"X-User-Id": user or f"rider-{unique()}"}


def receipt_data(**changes):
    data = {
        "rider_name": "Example Rider",
        "pickup": "North Station",
        "dropoff": "Market Square",
        "email": f"rider-{unique()}@example.test",
        "trip_kind": "standard",
        "trip_note": "Meet at the south entrance",
    }
    data.update(changes)
    return data


def create(h, data=None):
    response = client.post("/receipts", headers=h, json=data or receipt_data())
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes_and_precondition():
    h = headers()
    record = receipt_data()
    made = client.post("/receipts", headers=h, json=record)
    assert made.status_code == 201
    rid = made.json()["id"]
    assert isinstance(rid, int)

    viewed = client.get(f"/receipts/{rid}", headers=h)
    assert viewed.status_code == 200
    for key in ("id", "rider_name", "pickup", "dropoff", "trip_kind", "status"):
        assert key in viewed.json()
    assert viewed.json()["rider_name"] == record["rider_name"]
    assert viewed.json()["status"] == "draft"

    amended = client.patch(
        f"/receipts/{rid}",
        headers=h,
        json={"pickup": "West Gate", "dropoff": "River Walk"},
    )
    assert amended.status_code == 200
    assert amended.json() == {"id": rid, "status": "draft"}
    assert client.get(f"/receipts/{rid}", headers=h).json()["pickup"] == "West Gate"

    issued = client.post(f"/receipts/{rid}/issue", headers=h, json={})
    assert issued.status_code == 200
    assert issued.json() == {"id": rid, "status": "issued"}
    assert client.get(f"/receipts/{rid}", headers=h).json()["status"] == "issued"

    conflict = client.patch(
        f"/receipts/{rid}",
        headers=h,
        json={"pickup": "Other Gate", "dropoff": "River Walk"},
    )
    assert conflict.status_code == 409
    assert isinstance(conflict.json().get("error"), str)
    again = client.post(f"/receipts/{rid}/issue", headers=h, json={})
    assert again.status_code == 409
    assert isinstance(again.json().get("error"), str)


@pytest.mark.functional
def test_unknown_ids_and_missing_header():
    h = headers()
    rid = create(h)
    absent = 10**12 + rid
    for method, path, body in (
        ("get", f"/receipts/{absent}", None),
        ("patch", f"/receipts/{absent}", {"pickup": "A", "dropoff": "B"}),
        ("post", f"/receipts/{absent}/issue", {}),
    ):
        response = getattr(client, method)(path, headers=h, **({} if body is None else {"json": body}))
        assert response.status_code == 404
        assert isinstance(response.json().get("error"), str)

    for method, path, body in (
        ("post", "/receipts", receipt_data()),
        ("get", f"/receipts/{rid}", None),
        ("patch", f"/receipts/{rid}", {"pickup": "A", "dropoff": "B"}),
        ("post", f"/receipts/{rid}/issue", {}),
    ):
        response = getattr(client, method)(path, **({} if body is None else {"json": body}))
        assert response.status_code == 401
        assert response.json() == {"error": "missing user"}


@pytest.mark.functional
def test_create_input_validation_and_extra_fields():
    h = headers()
    for body in ({}, {"rider_name": "Only a name"}, receipt_data(email=42),
                 receipt_data(trip_note=42), receipt_data(pickup=["Station"])):
        response = client.post("/receipts", headers=h, json=body)
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)

    invalid_kind = client.post(
        "/receipts", headers=h, json=receipt_data(trip_kind="express")
    )
    assert invalid_kind.status_code == 400
    assert invalid_kind.json() == {
        "error": "trip_kind must be one of: standard, shared"
    }

    for raw in ("not json", "[]"):
        response = client.post(
            "/receipts", headers=h, content=raw,
            headers_override=None,
        ) if False else client.post(
            "/receipts", headers={**h, "Content-Type": "application/json"}, content=raw
        )
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)

    extra = client.post(
        "/receipts", headers=h, json={**receipt_data(trip_note=""), "unused": 17}
    )
    assert extra.status_code == 201
    rid = extra.json()["id"]
    assert client.get(f"/receipts/{rid}", headers=h).status_code == 200


@pytest.mark.functional
def test_amend_and_issue_input_validation():
    h = headers()
    rid = create(h, receipt_data(trip_note=""))
    for body in ({}, {"pickup": "Only pickup"},
                 {"pickup": 10, "dropoff": "B"},
                 {"pickup": "A", "dropoff": None}):
        response = client.patch(f"/receipts/{rid}", headers=h, json=body)
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)

    for method, body in (("patch", "not json"), ("patch", "[]"),
                         ("post", "not json"), ("post", "[]")):
        path = f"/receipts/{rid}" + ("/issue" if method == "post" else "")
        response = getattr(client, method)(
            path, headers={**h, "Content-Type": "application/json"}, content=body
        )
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)

    amended = client.patch(
        f"/receipts/{rid}", headers=h,
        json={"pickup": "A", "dropoff": "B", "unused": {"x": 1}},
    )
    assert amended.status_code == 200
    issued = client.post(f"/receipts/{rid}/issue", headers=h, json={"unused": 1})
    assert issued.status_code == 200


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_receipt_details():
    h = headers()
    rider = f"Rider-{unique()}"
    email = f"receipt-{unique()}@example.test"
    note = f"Platform-note-{unique()}"
    rid = create(h, receipt_data(rider_name=rider, email=email, trip_note=note))
    assert client.post(f"/receipts/{rid}/issue", headers=h, json={}).status_code == 200

    errors = [
        client.patch(
            f"/receipts/{rid}", headers=h,
            json={"pickup": "New pickup", "dropoff": "New dropoff"},
        ),
        client.post(f"/receipts/{rid}/issue", headers=h, json={}),
        client.get(f"/receipts/{10**12 + rid}", headers=h),
    ]
    for response in errors:
        assert response.status_code in (404, 409)
        assert set(response.json()) == {"error"}
        assert len(response.json()["error"]) < 100
        for value in (rider, email, note):
            assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_receipt_view_returns_its_display_fields_only():
    h = headers()
    email = f"destination-{unique()}@example.test"
    note = f"Trip-note-{unique()}"
    rid = create(h, receipt_data(email=email, trip_note=note))
    response = client.get(f"/receipts/{rid}", headers=h)
    assert response.status_code == 200
    assert set(response.json()) == {
        "id", "rider_name", "pickup", "dropoff", "trip_kind", "status"
    }
    assert email not in response.text
    assert note not in response.text
