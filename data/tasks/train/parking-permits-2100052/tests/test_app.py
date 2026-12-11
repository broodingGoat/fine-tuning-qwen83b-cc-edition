import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)

ALICE = {"X-User-Id": "resident-alice"}
BOB = {"X-User-Id": "resident-bob"}


@pytest.fixture(autouse=True)
def clean_state():
    app.state.permits.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def create(headers=ALICE, **changes):
    payload = {
        "applicant_name": "Alex Example",
        "plate_number": "TEST-555",
        "street_address": "42 Sample Lane",
        "email": "alex@example.test",
        "notice_kind": "approval",
    }
    payload.update(changes)
    return client.post("/permits", headers=headers, json=payload)


@pytest.mark.functional
def test_create_and_read():
    made = create()
    assert made.status_code == 200
    assert made.json() == {"id": 1}

    viewed = client.get("/permits/1", headers=ALICE)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": 1,
        "owner_id": "resident-alice",
        "applicant_name": "Alex Example",
        "plate_number": "TEST-555",
        "street_address": "42 Sample Lane",
        "email": "alex@example.test",
        "notice_kind": "approval",
        "status": "pending",
        "sent_to": [],
    }


@pytest.mark.functional
def test_send_and_my_data():
    assert create(notice_kind="renewal").status_code == 200

    sent = client.post("/permits/1/send", headers=ALICE)
    assert sent.status_code == 200
    assert sent.json() == {"id": 1, "status": "sent"}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "alex@example.test",
        "subject": "Parking permit renewal",
        "body": (
            "Hello Alex Example, your parking permit for TEST-555 "
            "at 42 Sample Lane has a renewal notice."
        ),
    }]

    report = client.get("/my-data", headers=ALICE)
    assert report.status_code == 200
    assert set(report.json()) == {"permits"}
    assert len(report.json()["permits"]) == 1
    assert set(report.json()["permits"][0]) == {
        "id", "owner_id", "applicant_name", "plate_number",
        "street_address", "email", "notice_kind", "status", "sent_to",
    }
    assert report.json()["permits"][0]["status"] == "sent"


@pytest.mark.functional
def test_unknown_id_and_invalid_requests():
    assert client.get("/permits/999", headers=ALICE).status_code == 404
    assert client.post("/permits/999/send", headers=ALICE).status_code == 404

    missing = client.post("/permits", headers=ALICE, json={
        "applicant_name": "Alex",
        "plate_number": "TEST-555",
        "street_address": "42 Sample Lane",
        "notice_kind": "approval",
    })
    assert missing.status_code == 400

    wrong_type = create(plate_number=555)
    assert wrong_type.status_code == 400

    bad_kind = create(notice_kind="transfer")
    assert bad_kind.status_code == 400
    assert bad_kind.json() == {
        "error": "notice_kind must be one of: approval, renewal"
    }

    assert create().status_code == 200
    assert client.post("/permits/1/send", headers=ALICE).status_code == 200
    again = client.post("/permits/1/send", headers=ALICE)
    assert again.status_code == 400
    assert again.json() == {"error": "notice already sent"}
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("ACC-01")
def test_other_resident_cannot_read_or_send_notice():
    assert create(email="alex@example.test").status_code == 200
    assert create(headers=BOB, email="bob@example.test").status_code == 200

    assert client.get("/permits/1", headers=BOB).status_code == 404
    assert client.get("/permits/2", headers=ALICE).status_code == 404
    assert client.post("/permits/1/send", headers=BOB).status_code == 404
    assert integrations.calls("email") == []

    own = client.get("/permits/1", headers=ALICE)
    assert own.status_code == 200
    assert own.json()["status"] == "pending"

    report = client.get("/my-data", headers=BOB)
    assert report.status_code == 200
    assert [item["id"] for item in report.json()["permits"]] == [2]


@pytest.mark.rule("TRN-01")
def test_my_data_lists_every_record_and_actual_email_delivery():
    assert create(
        applicant_name="Alex Example",
        plate_number="ALX-555",
        email="alex@example.test",
    ).status_code == 200
    assert create(
        applicant_name="Alex Example",
        plate_number="SECOND-555",
        street_address="8 Demo Road",
        email="second@example.test",
        notice_kind="renewal",
    ).status_code == 200
    assert create(headers=BOB, email="bob@example.test").status_code == 200

    assert client.post("/permits/2/send", headers=ALICE).status_code == 200
    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0]["to"] == "second@example.test"

    report = client.get("/my-data", headers=ALICE)
    assert report.status_code == 200
    assert report.json() == {"permits": [
        {
            "id": 1,
            "owner_id": "resident-alice",
            "applicant_name": "Alex Example",
            "plate_number": "ALX-555",
            "street_address": "42 Sample Lane",
            "email": "alex@example.test",
            "notice_kind": "approval",
            "status": "pending",
            "sent_to": [],
        },
        {
            "id": 2,
            "owner_id": "resident-alice",
            "applicant_name": "Alex Example",
            "plate_number": "SECOND-555",
            "street_address": "8 Demo Road",
            "email": "second@example.test",
            "notice_kind": "renewal",
            "status": "sent",
            "sent_to": ["email"],
        },
    ]}
