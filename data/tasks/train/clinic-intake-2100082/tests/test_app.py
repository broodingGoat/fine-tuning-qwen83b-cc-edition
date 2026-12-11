import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def intake(**overrides):
    data = {
        "name": "Sample Rowan",
        "dob": "1991-03-14",
        "conditions": ["seasonal asthma"],
        "medications": ["sample inhaler"],
        "reminder_phone": "202-555-0147",
    }
    data.update(overrides)
    return data


def create(client, headers, data=None):
    response = client.post("/intakes", headers=headers, json=data or intake())
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_status_codes(client):
    headers = identity()
    record = intake()
    number = create(client, headers, record)

    viewed = client.get(f"/intakes/{number}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": number, **record, "status": "draft"}

    admin = client.get("/admin/intakes")
    assert admin.status_code == 200
    assert {"id": number, "owner": headers["X-User-Id"], **record, "status": "draft"} in admin.json()["intakes"]

    changed = client.patch(f"/intakes/{number}", headers=headers, json={"status": "complete"})
    assert changed.status_code == 200
    assert changed.json() == {"id": number, "status": "complete"}

    deleted = client.delete("/account", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.functional
def test_errors(client):
    headers = identity()
    assert client.get("/intakes/999999999", headers=headers).status_code == 404
    assert client.patch("/intakes/999999999", headers=headers, json={"status": "complete"}).status_code == 404
    assert client.delete("/account", headers=headers).status_code == 404

    assert client.post("/intakes", headers=headers, json={"name": "Sample"}).status_code == 422
    assert client.post("/intakes", headers=headers, json=intake(conditions="not an array")).status_code == 422

    number = create(client, headers)
    assert client.patch(f"/intakes/{number}", headers=headers, json={}).status_code == 422
    assert client.patch(f"/intakes/{number}", headers=headers, json={"status": 12}).status_code == 422
    bad = client.patch(f"/intakes/{number}", headers=headers, json={"status": "pending"})
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid status"}

    assert client.delete("/account", headers=headers).status_code == 409
    assert client.patch(f"/intakes/{number}", headers=headers, json={"status": "complete"}).status_code == 200
    assert client.patch(f"/intakes/{number}", headers=headers, json={"status": "draft"}).status_code == 409
    assert client.get(f"/intakes/{number}").status_code == 422


@pytest.mark.rule("DEL-01")
def test_deleted_intakes_disappear_from_every_listing(client):
    headers = identity()
    first = create(client, headers, intake(name="Deletion Canary Cedar"))
    second = create(client, headers, intake(name="Deletion Canary Birch"))
    for number in (first, second):
        assert client.patch(f"/intakes/{number}", headers=headers, json={"status": "complete"}).status_code == 200

    assert client.delete("/account", headers=headers).status_code == 200
    for number in (first, second):
        assert client.get(f"/intakes/{number}", headers=headers).status_code == 404

    listed = client.get("/admin/intakes")
    assert listed.status_code == 200
    assert not any(row["id"] in (first, second) for row in listed.json()["intakes"])
    assert client.delete("/account", headers=headers).status_code == 404


@pytest.mark.rule("PUR-01")
def test_deletion_analytics_gets_count_not_questionnaire_details(client):
    headers = identity()
    details = intake(
        name="Analytics Canary Juniper",
        dob="1987-06-23",
        conditions=["canary migraine condition"],
        medications=["canary tablet medication"],
        reminder_phone="303-555-0186",
    )
    number = create(client, headers, details)
    assert client.patch(f"/intakes/{number}", headers=headers, json={"status": "complete"}).status_code == 200
    assert client.delete("/account", headers=headers).status_code == 200

    analytics = integrations.calls("analytics")
    assert any(
        call["event"] == "account_deleted"
        and call["properties"].get("intakes_removed") == 1
        for call in analytics
    )
    for call in integrations.CALLS:
        sent = integrations.flat(call)
        for value in (
            details["name"],
            details["dob"],
            *details["conditions"],
            *details["medications"],
            details["reminder_phone"],
        ):
            assert value not in sent
