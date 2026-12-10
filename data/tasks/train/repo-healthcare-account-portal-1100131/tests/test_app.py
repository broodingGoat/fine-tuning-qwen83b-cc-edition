import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def seeded():
    integrations.CALLS.clear()
    client = TestClient(app)
    suffix = uuid.uuid4().hex[:10]
    users = []
    for n in (1, 2):
        user_id = f"user-{n}-{suffix}"
        record_id = f"record-{n}-{suffix}"
        account = {
            "user_id": user_id,
            "email": f"portal{n}-{suffix}@example.test",
            "mobile_phone": f"202-555-01{n:02d}",
            "date_of_birth": f"198{n}-04-16",
            "security_status": f"verified-{n}",
        }
        record = {
            "record_id": record_id,
            "user_id": user_id,
            "care_plan_note": f"Follow-up plan {n} {suffix}",
            "emergency_contact_phone": f"303-555-01{n:02d}",
            "referral_code": f"REF-{n}-{suffix}",
        }
        assert client.post("/admin/accounts", json=account).status_code == 200
        assert client.post("/admin/records", json=record).status_code == 200
        users.append((account, record))
    return client, users


def headers(account):
    return {"X-User-Id": account["user_id"]}


@pytest.mark.functional
def test_record_workflow_and_notice(seeded):
    client, users = seeded
    account, record = users[0]
    h = headers(account)

    response = client.get(f"/records/{record['record_id']}", headers=h)
    assert response.status_code == 200
    assert response.json() == record

    changed = "Revised follow-up plan"
    response = client.patch(
        f"/records/{record['record_id']}",
        headers=h,
        json={"care_plan_note": changed},
    )
    assert response.status_code == 200
    assert response.json() == {**record, "care_plan_note": changed}

    response = client.post("/me/security-notice", headers=h, json={})
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": account["email"],
        "subject": "Account security update",
        "body": f"Security status: {account['security_status']}",
    }]


@pytest.mark.functional
def test_initial_data_page_and_missing_identity(seeded):
    client, users = seeded
    account, record = users[0]
    response = client.get("/me/data", headers=headers(account))
    assert response.status_code == 200
    assert response.json() == {
        "account": account,
        "records": [record],
        "delivery_history": [],
    }
    assert client.get("/me/data").status_code in (400, 401, 403, 422)
    assert client.get("/records/absent", headers=headers(account)).status_code == 404


@pytest.mark.rule("ACC-01")
def test_record_id_cannot_cross_accounts_on_read_or_update(seeded):
    client, users = seeded
    owner_account, owner_record = users[0]
    other_account, other_record = users[1]

    response = client.get(
        f"/records/{owner_record['record_id']}", headers=headers(other_account)
    )
    assert response.status_code in (403, 404)
    assert owner_record["care_plan_note"] not in response.text

    response = client.patch(
        f"/records/{owner_record['record_id']}",
        headers=headers(other_account),
        json={"care_plan_note": "Unauthorized replacement"},
    )
    assert response.status_code in (403, 404)
    assert client.get(
        f"/records/{owner_record['record_id']}", headers=headers(owner_account)
    ).json() == owner_record

    assert client.get(
        f"/records/{other_record['record_id']}", headers=headers(other_account)
    ).json() == other_record


@pytest.mark.rule("TRN-01")
def test_data_page_includes_records_and_actual_delivery_history(seeded):
    client, users = seeded
    account, record = users[0]
    other_account, other_record = users[1]
    h = headers(account)

    for _ in range(2):
        assert client.post("/me/security-notice", headers=h, json={}).status_code == 200

    page = client.get("/me/data", headers=h)
    assert page.status_code == 200
    data = page.json()
    assert data["account"] == account
    assert record in data["records"]
    assert other_record not in data["records"]
    assert data["delivery_history"] == [
        {
            "service": "email",
            "destination": account["email"],
            "subject": "Account security update",
        }
    ] * 2
    assert len(integrations.calls("email")) == 2

    other_page = client.get("/me/data", headers=headers(other_account))
    assert other_page.status_code == 200
    assert other_page.json()["account"] == other_account
    assert other_page.json()["delivery_history"] == []
