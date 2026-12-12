import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
OWNER = {"X-User-Id": "rider-one"}
OTHER = {"X-User-Id": "rider-two"}


def receipt(**changes):
    data = {
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
    }
    data.update(changes)
    return data


def create(headers=OWNER, **changes):
    response = client.post("/receipts", json=receipt(**changes), headers=headers)
    assert response.status_code == 201
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes_and_status_default():
    rid = create()
    viewed = client.get(f"/receipts/{rid}", headers=OWNER)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
        "status": "draft",
    }

    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "East Terminal", "dropoff": "Central Station", "status": "finalized"},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "East Terminal",
        "dropoff": "Central Station",
        "email": "rider@example.test",
        "status": "finalized",
    }

    deleted = client.delete(f"/receipts/{rid}", headers=OWNER)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/receipts/{rid}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_unknown_ids_on_every_id_route():
    missing = 987654321
    assert client.get(f"/receipts/{missing}", headers=OWNER).status_code == 404
    assert client.patch(
        f"/receipts/{missing}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    ).status_code == 404
    assert client.delete(f"/receipts/{missing}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_missing_header_on_every_route():
    rid = create()
    assert client.post("/receipts", json=receipt()).status_code == 400
    assert client.get(f"/receipts/{rid}").status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
    ).status_code == 400
    assert client.delete(f"/receipts/{rid}").status_code == 400


@pytest.mark.functional
def test_create_bad_bodies():
    for data in (
        {},
        {"rider_name": "A"},
        receipt(email=42),
        receipt(pickup=None),
        receipt(rider_name=["A"]),
    ):
        assert client.post("/receipts", json=data, headers=OWNER).status_code == 400
    assert client.post(
        "/receipts", data="not JSON", headers={**OWNER, "Content-Type": "application/json"}
    ).status_code == 400
    bad_status = client.post("/receipts", json=receipt(status="pending"), headers=OWNER)
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_patch_bad_bodies():
    rid = create()
    for data in (
        {},
        {"pickup": "A", "dropoff": "B"},
        {"pickup": 10, "dropoff": "B", "status": "draft"},
        {"pickup": "A", "dropoff": False, "status": "draft"},
    ):
        assert client.patch(f"/receipts/{rid}", json=data, headers=OWNER).status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        data="not JSON",
        headers={**OWNER, "Content-Type": "application/json"},
    ).status_code == 400
    bad_status = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "pending"},
        headers=OWNER,
    )
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_extra_fields_ignored():
    response = client.post(
        "/receipts", json=receipt(unused_field="anything"), headers=OWNER
    )
    assert response.status_code == 201
    rid = response.json()["id"]
    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft", "unused_field": 5},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json()["pickup"] == "A"
    assert "unused_field" not in changed.json()


@pytest.mark.functional
def test_finalized_receipt_cannot_be_changed():
    rid = create(status="finalized")
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)
    assert client.get(f"/receipts/{rid}", headers=OWNER).json()["status"] == "finalized"


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_reach_receipt_through_any_id_route():
    rid = create()
    assert client.get(f"/receipts/{rid}", headers=OTHER).status_code == 404
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "Changed", "dropoff": "Changed", "status": "finalized"},
        headers=OTHER,
    ).status_code == 404
    assert client.delete(f"/receipts/{rid}", headers=OTHER).status_code == 404
    own = client.get(f"/receipts/{rid}", headers=OWNER)
    assert own.status_code == 200
    assert own.json()["pickup"] == "North Terminal"


@pytest.mark.rule("ERR-01")
def test_conflict_error_does_not_return_receipt_details():
    markers = {
        "rider_name": "Canary Rider 7391",
        "pickup": "Canary Pickup 7391",
        "dropoff": "Canary Dropoff 7391",
        "email": "canary7391@example.test",
    }
    rid = create(status="finalized", **markers)
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    body = response.text
    assert isinstance(response.json().get("error"), str)
    assert len(body) < 250
    for value in markers.values():
        assert value not in body
    assert "Traceback" not in body
