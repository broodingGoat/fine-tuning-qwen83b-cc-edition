import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": f"reviewer-{uuid.uuid4().hex}"}


def create(headers, suffix="a"):
    payload = {
        "counterparty_name": f"Example Counterparty {suffix}",
        "counterparty_account": f"ACCT-555-000-{suffix}",
        "amount_cents": 27500,
        "currency": "USD",
        "contact_email": f"review-{suffix}-{uuid.uuid4().hex[:8]}@example.test",
        "review_note": f"Check the unusual reference {suffix}-555-0123",
    }
    response = client.post("/transfers", headers=headers, json=payload)
    assert response.status_code == 200
    assert set(response.json()) == {"id", "status"}
    return response.json()["id"], payload


@pytest.mark.functional
def test_check_results_and_timeout_notification():
    headers = identity()
    transfer_id, payload = create(headers)
    assert client.get(f"/transfers/{transfer_id}", headers=headers).json()["status"] == "pending"

    passed = client.post(
        f"/transfers/{transfer_id}/check", headers=headers, json={"check_code": "pass"}
    )
    assert passed.status_code == 200
    assert passed.json() == {"id": transfer_id, "status": "cleared", "error": None}
    assert integrations.calls("email") == []

    declined = client.post(
        f"/transfers/{transfer_id}/check",
        headers=headers,
        json={"check_code": "decline"},
    )
    assert declined.status_code == 200
    assert declined.json() == {
        "id": transfer_id,
        "status": "needs_review",
        "error": "Review needed",
    }

    timed_out = client.post(
        f"/transfers/{transfer_id}/check",
        headers=headers,
        json={"check_code": "timeout"},
    )
    assert timed_out.status_code == 503
    assert timed_out.json() == {"detail": "Check temporarily unavailable"}
    assert client.get(f"/transfers/{transfer_id}", headers=headers).json()["status"] == "check_failed"
    assert integrations.calls("email") == [{
        "service": "email",
        "to": payload["contact_email"],
        "subject": "Transfer check update",
        "body": f"Transfer {transfer_id} needs another check.",
    }]


@pytest.mark.functional
def test_bad_requests_and_owner_lookup():
    owner, other = identity(), identity()
    transfer_id, _ = create(owner)
    invalid = client.post(
        f"/transfers/{transfer_id}/check",
        headers=owner,
        json={"check_code": "unexpected"},
    )
    assert invalid.status_code == 400
    assert isinstance(invalid.json()["detail"], str)
    assert client.post(
        "/transfers",
        headers=owner,
        json={
            "counterparty_name": "Example",
            "counterparty_account": "ACCT-555",
            "amount_cents": -1,
            "currency": "USD",
            "contact_email": "example@example.test",
            "review_note": "Example",
        },
    ).status_code == 400
    assert client.get(f"/transfers/{transfer_id}", headers=other).status_code == 404
    assert client.post(
        f"/transfers/{transfer_id}/check",
        headers=other,
        json={"check_code": "pass"},
    ).status_code == 404
    assert client.get("/me/data", headers=other).json() == {
        "transfers": [],
        "outbound": [],
    }


@pytest.mark.functional
def test_delete_makes_detail_unavailable():
    headers = identity()
    transfer_id, _ = create(headers)
    deleted = client.delete(f"/transfers/{transfer_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/transfers/{transfer_id}", headers=headers).status_code == 404


@pytest.mark.rule("TRN-01")
def test_data_page_includes_stored_details_attempts_and_destinations():
    headers = identity()
    first, first_payload = create(headers, "first")
    second, second_payload = create(headers, "second")
    for code in ("decline", "timeout"):
        client.post(f"/transfers/{first}/check", headers=headers, json={"check_code": code})
    client.post(f"/transfers/{second}/check", headers=headers, json={"check_code": "pass"})

    data = client.get("/me/data", headers=headers)
    assert data.status_code == 200
    rows = {str(row["id"]): row for row in data.json()["transfers"]}
    assert set(rows) == {str(first), str(second)}
    for transfer_id, payload in ((first, first_payload), (second, second_payload)):
        row = rows[str(transfer_id)]
        assert row["owner_id"] == headers["X-User-Id"]
        for field, value in payload.items():
            assert row[field] == value
    assert rows[str(first)]["status"] == "check_failed"
    assert rows[str(first)]["check_attempts"] == [
        {"check_code": "decline", "result": "needs_review"},
        {"check_code": "timeout", "result": "check_failed"},
    ]
    assert rows[str(second)]["check_attempts"] == [
        {"check_code": "pass", "result": "cleared"}
    ]
    assert data.json()["outbound"] == [{
        "transfer_id": first,
        "service": "email",
        "destination": first_payload["contact_email"],
    }]


@pytest.mark.rule("MIN-01")
def test_transfer_detail_has_only_queue_display_fields():
    headers = identity()
    transfer_id, payload = create(headers)
    client.post(f"/transfers/{transfer_id}/check", headers=headers, json={"check_code": "timeout"})
    response = client.get(f"/transfers/{transfer_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": transfer_id,
        "counterparty_name": payload["counterparty_name"],
        "amount_cents": payload["amount_cents"],
        "currency": payload["currency"],
        "status": "check_failed",
    }


@pytest.mark.rule("DEL-01")
def test_delete_removes_transfer_attempts_and_outbound_history():
    headers = identity()
    removed, removed_payload = create(headers, "removed")
    retained, _ = create(headers, "retained")
    client.post(f"/transfers/{removed}/check", headers=headers, json={"check_code": "timeout"})
    client.post(f"/transfers/{retained}/check", headers=headers, json={"check_code": "pass"})

    assert client.delete(f"/transfers/{removed}", headers=headers).json() == {"deleted": True}
    data = client.get("/me/data", headers=headers).json()
    assert [str(row["id"]) for row in data["transfers"]] == [str(retained)]
    assert data["outbound"] == []
    assert removed_payload["counterparty_account"] not in repr(data)
    assert removed_payload["contact_email"] not in repr(data)
    assert client.get(f"/transfers/{removed}", headers=headers).status_code == 404
