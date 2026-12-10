import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def rider():
    return {"X-User-Id": f"rider-{uuid.uuid4().hex}"}


def create(headers, *, name="Casey Example", email="casey@example.test",
           created_on="2035-03-25"):
    response = client.post(
        "/receipts",
        headers=headers,
        json={
            "rider_name": name,
            "pickup": "North Terminal",
            "dropoff": "Harbor Hotel",
            "email": email,
            "created_on": created_on,
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_create_view_and_send_receipt():
    headers = rider()
    receipt_id = create(headers)
    response = client.get(f"/receipts/{receipt_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": receipt_id,
        "rider_name": "Casey Example",
        "pickup": "North Terminal",
        "dropoff": "Harbor Hotel",
        "email": "casey@example.test",
        "created_on": "2035-03-25",
    }

    response = client.post(
        f"/receipts/{receipt_id}/send",
        headers=headers,
        json={"sent_on": "2035-03-26"},
    )
    assert response.status_code == 200
    assert response.json() == {"id": receipt_id, "sent": True}
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "casey@example.test"
    for text in ("Casey Example", "North Terminal", "Harbor Hotel"):
        assert text in emails[0]["body"]


@pytest.mark.functional
def test_rider_routes_use_header_identity():
    owner, other = rider(), rider()
    receipt_id = create(owner)
    assert client.get(f"/receipts/{receipt_id}", headers=other).status_code == 404
    assert client.post(
        f"/receipts/{receipt_id}/send",
        headers=other,
        json={"sent_on": "2035-03-26"},
    ).status_code == 404
    assert client.delete(f"/receipts/{receipt_id}", headers=other).status_code == 404
    assert client.get(f"/receipts/{receipt_id}", headers=owner).status_code == 200


@pytest.mark.functional
def test_retention_boundary_and_missing_receipt():
    headers = rider()
    expired = create(headers, created_on="2035-03-01")
    boundary = create(headers, created_on="2035-03-02")
    response = client.post("/admin/retention/run", json={"today": "2035-04-01"})
    assert response.status_code == 200
    assert response.json()["removed_count"] >= 1
    assert client.get(f"/receipts/{expired}", headers=headers).status_code == 404
    assert client.get(f"/receipts/{boundary}", headers=headers).status_code == 200
    assert client.get("/receipts/999999999", headers=headers).status_code == 404


@pytest.mark.rule("DEL-01")
def test_deleting_receipt_removes_it_from_data_page_and_delivery_activity():
    headers = rider()
    receipt_id = create(
        headers, name="Delete Me", email="delete-me@example.test"
    )
    kept_id = create(headers, name="Keep Me", email="keep-me@example.test")
    for rid in (receipt_id, kept_id):
        assert client.post(
            f"/receipts/{rid}/send",
            headers=headers,
            json={"sent_on": "2035-03-26"},
        ).status_code == 200

    response = client.delete(f"/receipts/{receipt_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/receipts/{receipt_id}", headers=headers).status_code == 404
    data = client.get("/me/data", headers=headers).json()
    assert {item["id"] for item in data["receipts"]} == {kept_id}
    assert {item["receipt_id"] for item in data["deliveries"]} == {kept_id}
    assert "delete-me@example.test" not in repr(data)


@pytest.mark.rule("DEL-01")
def test_retention_removes_expired_receipt_and_its_delivery_activity():
    headers = rider()
    expired = create(
        headers,
        name="Old Trip",
        email="old-trip@example.test",
        created_on="2035-03-01",
    )
    kept = create(
        headers,
        name="Recent Trip",
        email="recent-trip@example.test",
        created_on="2035-03-25",
    )
    for rid in (expired, kept):
        assert client.post(
            f"/receipts/{rid}/send",
            headers=headers,
            json={"sent_on": "2035-03-26"},
        ).status_code == 200

    assert client.post(
        "/admin/retention/run", json={"today": "2035-04-01"}
    ).status_code == 200
    data = client.get("/me/data", headers=headers).json()
    assert {item["id"] for item in data["receipts"]} == {kept}
    assert {item["receipt_id"] for item in data["deliveries"]} == {kept}
    assert "old-trip@example.test" not in repr(data)


@pytest.mark.rule("TRN-01")
def test_data_page_lists_all_receipts_and_actual_email_destinations():
    headers, other = rider(), rider()
    first = create(headers, name="First Rider", email="first@example.test")
    second = create(headers, name="Second Rider", email="second@example.test")
    outsider = create(other, name="Other Rider", email="other@example.test")
    for rid, date in ((first, "2035-03-26"), (second, "2035-03-27")):
        assert client.post(
            f"/receipts/{rid}/send",
            headers=headers,
            json={"sent_on": date},
        ).status_code == 200

    data_response = client.get("/me/data", headers=headers)
    assert data_response.status_code == 200
    data = data_response.json()
    receipts = {item["id"]: item for item in data["receipts"]}
    assert set(receipts) == {first, second}
    assert outsider not in receipts
    assert receipts[first] == client.get(f"/receipts/{first}", headers=headers).json()
    assert receipts[second] == client.get(f"/receipts/{second}", headers=headers).json()
    assert {
        (item["receipt_id"], item["service"], item["destination"], item["sent_on"])
        for item in data["deliveries"]
    } == {
        (first, "email", "first@example.test", "2035-03-26"),
        (second, "email", "second@example.test", "2035-03-27"),
    }
    assert {call["to"] for call in integrations.calls("email")} == {
        "first@example.test",
        "second@example.test",
    }


@pytest.mark.rule("TRN-01")
def test_data_page_reflects_multiple_deliveries_of_one_receipt():
    headers = rider()
    receipt_id = create(headers, email="repeat@example.test")
    for date in ("2035-03-26", "2035-03-27"):
        assert client.post(
            f"/receipts/{receipt_id}/send",
            headers=headers,
            json={"sent_on": date},
        ).status_code == 200

    data = client.get("/me/data", headers=headers).json()
    assert len([r for r in data["receipts"] if r["id"] == receipt_id]) == 1
    assert sorted(
        (d["service"], d["destination"], d["sent_on"])
        for d in data["deliveries"]
        if d["receipt_id"] == receipt_id
    ) == [
        ("email", "repeat@example.test", "2035-03-26"),
        ("email", "repeat@example.test", "2035-03-27"),
    ]
