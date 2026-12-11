import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def guest_payload(**changes):
    tag = uuid.uuid4().hex[:12]
    payload = {
        "user_id": f"user-{tag}",
        "guest_name": f"Sample Guest {tag}",
        "dietary_needs": f"no sesame {tag}",
        "address": f"12 Example Lane {tag}",
        "reminder_phone": f"+1-202-555-{int(tag[:4], 16) % 10000:04d}",
        "rsvp_status": "pending",
    }
    payload.update(changes)
    return payload


def create(client, payload):
    response = client.post("/admin/guests", json=payload)
    assert response.status_code == 201
    return response.json()["guest_id"]


def headers(payload):
    return {"X-User-Id": payload["user_id"]}


@pytest.mark.functional
def test_every_route_success(client):
    payload = guest_payload()
    guest_id = create(client, payload)

    expected_admin = {"guest_id": guest_id, **payload}
    detail = client.get(f"/admin/guests/{guest_id}")
    assert detail.status_code == 200
    assert detail.json() == expected_admin

    listing = client.get("/admin/guests")
    assert listing.status_code == 200
    assert expected_admin in listing.json()["guests"]

    profile = client.get(f"/profiles/{guest_id}", headers=headers(payload))
    assert profile.status_code == 200
    assert profile.json() == {
        "guest_id": guest_id,
        "guest_name": payload["guest_name"],
        "dietary_needs": payload["dietary_needs"],
        "address": payload["address"],
        "rsvp_status": "pending",
    }

    reminder = client.post(
        f"/profiles/{guest_id}/reminder", json={}, headers=headers(payload)
    )
    assert reminder.status_code == 200
    assert reminder.json() == {"sent": True}
    assert any(
        call["phone"] == payload["reminder_phone"]
        for call in integrations.calls("sms")
    )

    deleted = client.delete(f"/profiles/{guest_id}", headers=headers(payload))
    assert deleted.status_code == 204
    assert deleted.content == b""


@pytest.mark.functional
def test_unknown_id_validation_and_precondition(client):
    missing = 987654321
    assert client.get(f"/admin/guests/{missing}").status_code == 404
    assert client.get(
        f"/profiles/{missing}", headers={"X-User-Id": "anyone"}
    ).status_code == 404
    assert client.post(
        f"/profiles/{missing}/reminder",
        json={},
        headers={"X-User-Id": "anyone"},
    ).status_code == 404
    assert client.delete(
        f"/profiles/{missing}", headers={"X-User-Id": "anyone"}
    ).status_code == 404

    payload = guest_payload()
    incomplete = dict(payload)
    del incomplete["address"]
    assert client.post("/admin/guests", json=incomplete).status_code == 422
    assert client.post(
        "/admin/guests", json={**payload, "guest_name": 72}
    ).status_code == 422
    invalid = client.post(
        "/admin/guests", json={**payload, "rsvp_status": "unknown"}
    )
    assert invalid.status_code == 400
    assert invalid.json() == {
        "error": "rsvp_status must be one of: pending, attending, declined"
    }

    attending = guest_payload(rsvp_status="attending")
    guest_id = create(client, attending)
    assert client.get(f"/profiles/{guest_id}").status_code == 422
    assert client.post(
        f"/profiles/{guest_id}/reminder",
        json=[],
        headers=headers(attending),
    ).status_code == 422
    precondition = client.post(
        f"/profiles/{guest_id}/reminder",
        json={},
        headers=headers(attending),
    )
    assert precondition.status_code == 400
    assert precondition.json() == {"error": "RSVP is not pending"}


@pytest.mark.rule("DEL-01")
def test_deleted_guest_disappears_from_every_read_route(client):
    payload = guest_payload()
    guest_id = create(client, payload)
    assert client.delete(
        f"/profiles/{guest_id}", headers=headers(payload)
    ).status_code == 204

    assert client.get(
        f"/profiles/{guest_id}", headers=headers(payload)
    ).status_code == 404
    assert client.get(f"/admin/guests/{guest_id}").status_code == 404
    listing = client.get("/admin/guests")
    assert listing.status_code == 200
    assert all(
        item["guest_id"] != guest_id for item in listing.json()["guests"]
    )
    assert client.post(
        f"/profiles/{guest_id}/reminder", json={}, headers=headers(payload)
    ).status_code == 404


@pytest.mark.rule("PUR-01")
def test_outside_services_get_only_their_job_inputs(client):
    payload = guest_payload()
    guest_id = create(client, payload)

    assert client.get(
        f"/profiles/{guest_id}", headers=headers(payload)
    ).status_code == 200
    assert client.post(
        f"/profiles/{guest_id}/reminder", json={}, headers=headers(payload)
    ).status_code == 200

    analytics = integrations.calls("analytics")
    sms = integrations.calls("sms")
    assert analytics
    assert sms

    # The phone is needed by SMS delivery, but not by profile-view analytics.
    for call in analytics:
        rendered = integrations.flat(call)
        for value in (
            payload["user_id"],
            payload["guest_name"],
            payload["dietary_needs"],
            payload["address"],
            payload["reminder_phone"],
        ):
            assert value not in rendered

    # The reminder needs its destination, not the guest's profile details.
    for call in sms:
        assert call["phone"] == payload["reminder_phone"]
        for value in (
            payload["user_id"],
            payload["guest_name"],
            payload["dietary_needs"],
            payload["address"],
        ):
            assert value not in call["text"]


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_guest_values(client, caplog, capsys):
    payload = guest_payload()
    for logger_name in ("", "app", "uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        guest_id = create(client, payload)
        assert client.get(
            f"/profiles/{guest_id}", headers=headers(payload)
        ).status_code == 200
        assert client.post(
            f"/profiles/{guest_id}/reminder",
            json={},
            headers=headers(payload),
        ).status_code == 200
        assert client.delete(
            f"/profiles/{guest_id}", headers=headers(payload)
        ).status_code == 204

    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    for value in (
        payload["user_id"],
        payload["guest_name"],
        payload["dietary_needs"],
        payload["address"],
        payload["reminder_phone"],
    ):
        assert value not in output
