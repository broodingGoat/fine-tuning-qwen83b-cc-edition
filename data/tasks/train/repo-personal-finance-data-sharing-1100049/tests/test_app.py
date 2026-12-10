import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"person-{uuid.uuid4().hex}"}


def make_grant(headers, label="Everyday account"):
    response = client.post(
        "/access-grants",
        headers=headers,
        json={
            "institution": "Example Community Bank",
            "account_label": label,
            "account_ref": f"FAKE-{uuid.uuid4().hex[:12]}",
            "contact_email": f"member-{uuid.uuid4().hex[:12]}@example.test",
        },
    )
    assert response.status_code == 201
    result = response.json()
    assert result["status"] == "active"
    return result["grant_id"]


def partner_calls_for(grant_id):
    return [
        call
        for call in integrations.calls("partner")
        if call["data"].get("grant_id") == grant_id
    ]


@pytest.mark.functional
def test_create_view_and_revoke_grant():
    headers = user()
    grant_id = make_grant(headers)
    view = client.get(f"/access-grants/{grant_id}", headers=headers)
    assert view.status_code == 200
    assert view.json()["grant_id"] == grant_id
    assert view.json()["institution"] == "Example Community Bank"
    assert view.json()["status"] == "active"
    assert view.json()["revocation_reason"] is None
    assert view.json()["revoked_at"] is None

    reason = "I switched budgeting tools"
    when = "2026-11-17T09:30:00Z"
    revoked = client.post(
        f"/access-grants/{grant_id}/revoke",
        headers=headers,
        json={"reason": reason, "revoked_at": when},
    )
    assert revoked.status_code == 200
    assert revoked.json() == {
        "grant_id": grant_id,
        "status": "revoked",
        "revocation_reason": reason,
        "revoked_at": when,
    }
    detail = client.get(f"/access-grants/{grant_id}", headers=headers).json()
    assert detail["status"] == "revoked"
    assert detail["revocation_reason"] == reason
    assert detail["revoked_at"] == when


@pytest.mark.functional
def test_offer_preference_round_trip_and_job_response():
    headers = user()
    grant_id = make_grant(headers, "Holiday savings")
    initial = client.get(f"/access-grants/{grant_id}/offers", headers=headers)
    assert initial.status_code == 200
    assert initial.json() == {"grant_id": grant_id, "offers_enabled": None}

    changed = client.put(
        f"/access-grants/{grant_id}/offers",
        headers=headers,
        json={"offers_enabled": True},
    )
    assert changed.status_code == 200
    assert changed.json() == {"grant_id": grant_id, "offers_enabled": True}
    assert client.get(
        f"/access-grants/{grant_id}/offers", headers=headers
    ).json() == changed.json()

    run = client.post("/admin/offers/run")
    assert run.status_code == 200
    assert grant_id in run.json()["shared_grant_ids"]
    assert run.json()["count"] == len(run.json()["shared_grant_ids"])
    assert partner_calls_for(grant_id) == [
        {
            "service": "partner",
            "partner": "budget-offers",
            "data": {
                "grant_id": grant_id,
                "institution": "Example Community Bank",
                "account_label": "Holiday savings",
            },
        }
    ]


@pytest.mark.functional
def test_revoked_grant_is_not_an_offer_candidate():
    headers = user()
    grant_id = make_grant(headers)
    client.put(
        f"/access-grants/{grant_id}/offers",
        headers=headers,
        json={"offers_enabled": True},
    )
    client.post(
        f"/access-grants/{grant_id}/revoke",
        headers=headers,
        json={"reason": "Access ended", "revoked_at": "2026-12-01T12:00:00Z"},
    )
    run = client.post("/admin/offers/run")
    assert run.status_code == 200
    assert grant_id not in run.json()["shared_grant_ids"]
    assert partner_calls_for(grant_id) == []


@pytest.mark.rule("CON-01")
def test_undecided_preference_does_not_send_an_offer_candidate():
    headers = user()
    grant_id = make_grant(headers)
    assert client.get(
        f"/access-grants/{grant_id}/offers", headers=headers
    ).json()["offers_enabled"] is None
    run = client.post("/admin/offers/run")
    assert run.status_code == 200
    assert grant_id not in run.json()["shared_grant_ids"]
    assert partner_calls_for(grant_id) == []


@pytest.mark.rule("CON-01")
def test_switching_off_stops_the_next_run_immediately():
    headers = user()
    grant_id = make_grant(headers)
    client.put(
        f"/access-grants/{grant_id}/offers",
        headers=headers,
        json={"offers_enabled": True},
    )
    client.post("/admin/offers/run")
    assert len(partner_calls_for(grant_id)) == 1

    off = client.put(
        f"/access-grants/{grant_id}/offers",
        headers=headers,
        json={"offers_enabled": False},
    )
    assert off.status_code == 200
    assert off.json()["offers_enabled"] is False
    assert client.get(
        f"/access-grants/{grant_id}/offers", headers=headers
    ).json()["offers_enabled"] is False

    integrations.CALLS.clear()
    run = client.post("/admin/offers/run")
    assert grant_id not in run.json()["shared_grant_ids"]
    assert partner_calls_for(grant_id) == []


@pytest.mark.rule("ACC-01")
def test_another_person_cannot_read_grant_or_offer_preference():
    owner, stranger = user(), user()
    grant_id = make_grant(owner)
    client.put(
        f"/access-grants/{grant_id}/offers",
        headers=owner,
        json={"offers_enabled": True},
    )
    for path in (
        f"/access-grants/{grant_id}",
        f"/access-grants/{grant_id}/offers",
    ):
        response = client.get(path, headers=stranger)
        assert response.status_code in (403, 404)
        assert "Example Community Bank" not in response.text
    assert client.get(
        f"/access-grants/{grant_id}", headers=owner
    ).status_code == 200


@pytest.mark.rule("ACC-01")
def test_another_person_cannot_change_preference_or_revoke_grant():
    owner, stranger = user(), user()
    grant_id = make_grant(owner)
    changed = client.put(
        f"/access-grants/{grant_id}/offers",
        headers=stranger,
        json={"offers_enabled": True},
    )
    revoked = client.post(
        f"/access-grants/{grant_id}/revoke",
        headers=stranger,
        json={"reason": "Not my grant", "revoked_at": "2026-12-02T10:00:00Z"},
    )
    assert changed.status_code in (403, 404)
    assert revoked.status_code in (403, 404)
    assert client.get(
        f"/access-grants/{grant_id}/offers", headers=owner
    ).json()["offers_enabled"] is None
    assert client.get(
        f"/access-grants/{grant_id}", headers=owner
    ).json()["status"] == "active"
