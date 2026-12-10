import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


@pytest.fixture
def identity():
    return "ledger-user-" + uuid.uuid4().hex


def headers(user):
    return {"X-User-Id": user}


def details(tag=None):
    tag = tag or uuid.uuid4().hex[:10]
    return {
        "payee_account_number": "771234" + tag,
        "payee_routing_code": "82-" + tag,
        "payee_name": "Payee-" + tag,
        "amount": 43.75,
        "transfer_memo": "ledger-memo-" + tag,
        "receipt_email": "receipt-" + tag + "@example.test",
    }


def create(client, user, data):
    response = client.post("/transfers", headers=headers(user), json=data)
    assert response.status_code == 200, response.text
    return response.json()["transfer_id"]


@pytest.mark.functional
def test_create_and_read_transfer(client, identity):
    data = details()
    response = client.post("/transfers", headers=headers(identity), json=data)
    assert response.status_code == 200
    created = response.json()
    assert created["status"] == "queued"
    transfer_id = created["transfer_id"]

    item = client.get(f"/transfers/{transfer_id}", headers=headers(identity))
    assert item.status_code == 200
    assert item.json() == {"transfer_id": transfer_id, **data, "status": "queued"}
    listing = client.get("/transfers", headers=headers(identity))
    assert listing.status_code == 200
    assert item.json() in listing.json()["transfers"]


@pytest.mark.functional
def test_admin_sends_pending_receipt(client, identity):
    data = details()
    transfer_id = create(client, identity, data)
    pending = client.get("/admin/notification-jobs")
    assert pending.status_code == 200
    assert {
        "transfer_id": transfer_id,
        "receipt_email": data["receipt_email"],
        "amount": data["amount"],
    } in pending.json()["jobs"]

    response = client.post("/admin/notification-jobs/run", json={})
    assert response.status_code == 200
    assert response.json()["sent"] >= 1
    calls = [
        call for call in integrations.calls("email")
        if call["to"] == data["receipt_email"]
    ]
    assert len(calls) == 1
    assert transfer_id in calls[0]["body"]
    assert str(data["amount"]) in calls[0]["body"]
    assert client.get(
        f"/transfers/{transfer_id}", headers=headers(identity)
    ).json()["status"] == "sent"
    assert all(
        job["transfer_id"] != transfer_id
        for job in client.get("/admin/notification-jobs").json()["jobs"]
    )


@pytest.mark.functional
def test_delete_removes_transfer_from_user_views(client, identity):
    transfer_id = create(client, identity, details())
    response = client.delete(f"/transfers/{transfer_id}", headers=headers(identity))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(
        f"/transfers/{transfer_id}", headers=headers(identity)
    ).status_code != 200
    assert all(
        row["transfer_id"] != transfer_id
        for row in client.get("/transfers", headers=headers(identity)).json()["transfers"]
    )


@pytest.mark.rule("DEL-01")
def test_deleting_queued_transfer_removes_notification_job(client, identity):
    data = details()
    transfer_id = create(client, identity, data)
    assert client.delete(
        f"/transfers/{transfer_id}", headers=headers(identity)
    ).status_code == 200

    jobs = client.get("/admin/notification-jobs")
    assert jobs.status_code == 200
    assert all(job["transfer_id"] != transfer_id for job in jobs.json()["jobs"])
    assert all(
        data["receipt_email"] not in repr(job) for job in jobs.json()["jobs"]
    )

    assert client.post("/admin/notification-jobs/run", json={}).status_code == 200
    assert not [
        call for call in integrations.calls("email")
        if call["to"] == data["receipt_email"]
    ]


@pytest.mark.rule("DEL-01")
def test_deleted_transfer_cannot_reappear_after_job_run(client, identity):
    data = details()
    transfer_id = create(client, identity, data)
    client.delete(f"/transfers/{transfer_id}", headers=headers(identity))
    client.post("/admin/notification-jobs/run", json={})

    assert client.get(
        f"/transfers/{transfer_id}", headers=headers(identity)
    ).status_code != 200
    assert all(
        row["transfer_id"] != transfer_id
        for row in client.get("/transfers", headers=headers(identity)).json()["transfers"]
    )
    assert all(
        job["transfer_id"] != transfer_id
        for job in client.get("/admin/notification-jobs").json()["jobs"]
    )


@pytest.mark.rule("PUR-01")
def test_receipt_service_gets_receipt_information(client, identity):
    data = details("purpose" + uuid.uuid4().hex[:8])
    transfer_id = create(client, identity, data)
    client.post("/admin/notification-jobs/run", json={})

    calls = [
        call for call in integrations.calls("email")
        if call["to"] == data["receipt_email"]
    ]
    assert len(calls) == 1
    delivered = repr(calls[0])
    assert transfer_id in delivered
    assert str(data["amount"]) in delivered
    for ledger_field in (
        "payee_account_number",
        "payee_routing_code",
        "payee_name",
        "transfer_memo",
    ):
        assert data[ledger_field] not in delivered


@pytest.mark.rule("PUR-01")
def test_another_receipt_does_not_carry_ledger_details(client, identity):
    first = details("first" + uuid.uuid4().hex[:8])
    second = details("second" + uuid.uuid4().hex[:8])
    create(client, identity, first)
    create(client, identity, second)
    client.post("/admin/notification-jobs/run", json={})

    receipts = {
        call["to"]: call
        for call in integrations.calls("email")
        if call["to"] in (first["receipt_email"], second["receipt_email"])
    }
    assert set(receipts) == {first["receipt_email"], second["receipt_email"]}
    for receipt in receipts.values():
        text = repr(receipt)
        for data in (first, second):
            assert data["payee_account_number"] not in text
            assert data["payee_routing_code"] not in text
            assert data["payee_name"] not in text
            assert data["transfer_memo"] not in text
