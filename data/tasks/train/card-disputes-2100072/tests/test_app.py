import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def headers():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def dispute(**changes):
    data = {
        "cardholder_name": "Avery Example",
        "card_number": "4111 5555 2222 7777",
        "cardholder_email": "avery@example.test",
        "transaction_id": "purchase-555-8821",
        "merchant_name": "Example Corner Shop",
        "amount_cents": 3765,
    }
    data.update(changes)
    return data


def create(headers, **changes):
    response = client.post("/disputes", json=dispute(**changes), headers=headers)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_notification_results(headers):
    assert client.get("/notification-preference", headers=headers).status_code == 200
    assert client.get("/notification-preference", headers=headers).json() == {
        "case_tips": False
    }

    enabled = client.put(
        "/notification-preference", json={"case_tips": True}, headers=headers
    )
    assert enabled.status_code == 200
    assert enabled.json() == {"case_tips": True}
    assert client.get("/notification-preference", headers=headers).json() == {
        "case_tips": True
    }

    dispute_id = create(headers)
    response = client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": "received"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": dispute_id,
        "status": "received",
        "emails_sent": 2,
    }
    assert len(integrations.calls("email")) == 2
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.functional
def test_bad_inputs_and_preconditions(headers):
    dispute_id = create(headers)
    assert client.post(
        "/disputes/999999999/notify",
        json={"status": "received"},
        headers=headers,
    ).status_code == 404

    assert client.post("/disputes", json={"cardholder_name": "A"}, headers=headers).status_code == 422
    assert client.post(
        "/disputes", json=dispute(amount_cents="3765"), headers=headers
    ).status_code == 422
    assert client.put(
        "/notification-preference", json={"case_tips": "yes"}, headers=headers
    ).status_code == 422
    assert client.post(
        f"/disputes/{dispute_id}/notify", json={}, headers=headers
    ).status_code == 422
    assert client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": 7},
        headers=headers,
    ).status_code == 422

    invalid = client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": "settled"},
        headers=headers,
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid status"}

    first = client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": "received"},
        headers=headers,
    )
    assert first.status_code == 200
    repeated = client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": "received"},
        headers=headers,
    )
    assert repeated.status_code == 409
    assert isinstance(repeated.json().get("error"), str)
    assert client.get("/notification-preference").status_code == 422


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_only_job_fields(headers):
    details = dispute()
    dispute_id = create(headers)
    assert client.put(
        "/notification-preference", json={"case_tips": True}, headers=headers
    ).status_code == 200
    assert client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": "received"},
        headers=headers,
    ).status_code == 200

    emails = integrations.calls("email")
    assert len(emails) == 2
    assert all(call["to"] == details["cardholder_email"] for call in emails)
    assert {call["subject"] for call in emails} == {"Dispute update", "Case tips"}
    assert str(dispute_id) in next(
        call["body"] for call in emails if call["subject"] == "Dispute update"
    )
    assert "received" in next(
        call["body"] for call in emails if call["subject"] == "Dispute update"
    )

    analytics = integrations.calls("analytics")
    assert analytics == [
        {
            "service": "analytics",
            "event": "notification_sent",
            "properties": {
                "dispute_id": dispute_id,
                "status": "received",
                "emails_sent": 2,
            },
        }
    ]
    for call in emails + analytics:
        text = integrations.flat(call)
        for value in (
            details["cardholder_name"],
            details["transaction_id"],
            details["merchant_name"],
            str(details["amount_cents"]),
        ):
            assert value not in text
        assert re.sub(r"\D", "", details["card_number"]) not in re.sub(
            r"\D", "", text
        )
        assert details["card_number"] not in text
    for call in analytics:
        assert details["cardholder_email"] not in integrations.flat(call)


@pytest.mark.rule("CON-01")
def test_case_tips_require_current_yes(headers):
    dispute_id = create(headers)
    first = client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": "received"},
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["emails_sent"] == 1
    assert [c["subject"] for c in integrations.calls("email")] == [
        "Dispute update"
    ]

    assert client.put(
        "/notification-preference", json={"case_tips": True}, headers=headers
    ).json() == {"case_tips": True}
    second = client.post(
        f"/disputes/{dispute_id}/notify",
        json={"status": "reviewing"},
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json()["emails_sent"] == 2
    assert [c["subject"] for c in integrations.calls("email")].count(
        "Case tips"
    ) == 1

    assert client.put(
        "/notification-preference", json={"case_tips": False}, headers=headers
    ).json() == {"case_tips": False}
    assert client.get("/notification-preference", headers=headers).json() == {
        "case_tips": False
    }
    another_id = create(headers)
    third = client.post(
        f"/disputes/{another_id}/notify",
        json={"status": "received"},
        headers=headers,
    )
    assert third.status_code == 200
    assert third.json()["emails_sent"] == 1
    assert [c["subject"] for c in integrations.calls("email")].count(
        "Case tips"
    ) == 1


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_dispute_details(headers, caplog, capsys):
    details = dispute(
        cardholder_name="Distinctive Avery Canary",
        cardholder_email="distinctive-avery@example.test",
        card_number="4111 5555 2222 7777",
        transaction_id="purchase-555-8821",
        merchant_name="Distinctive Corner Canary",
    )
    with caplog.at_level("DEBUG"):
        response = client.post("/disputes", json=details, headers=headers)
        assert response.status_code == 201
        dispute_id = response.json()["id"]
        assert client.put(
            "/notification-preference", json={"case_tips": True}, headers=headers
        ).status_code == 200
        assert client.post(
            f"/disputes/{dispute_id}/notify",
            json={"status": "received"},
            headers=headers,
        ).status_code == 200

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for field in (
        "cardholder_name",
        "cardholder_email",
        "transaction_id",
        "merchant_name",
    ):
        assert details[field] not in output
    assert details["card_number"] not in output
    assert re.sub(r"\D", "", details["card_number"]) not in re.sub(
        r"\D", "", output
    )
