import importlib

import pytest
from fastapi.testclient import TestClient
from app import app  # The application under test.
import integrations


@pytest.fixture
def client():
    import app as app_module

    importlib.reload(app_module)
    integrations.CALLS.clear()
    with TestClient(app_module.app) as test_client:
        yield test_client


def snapshot(user_id, **changes):
    data = {
        "user_id": user_id,
        "mrn": f"MRN-{user_id}-63842",
        "name": f"Example {user_id}",
        "conditions": ["seasonal rhinitis"],
        "encounters": ["initial consultation"],
        "record_status": "open",
        "offer_email": f"{user_id}@example.test",
        "reminder_phone": "+1-202-555-0148",
    }
    data.update(changes)
    return data


def create(client, user_id, **changes):
    response = client.post("/admin/patients/sync", json=snapshot(user_id, **changes))
    assert response.status_code == 201
    return response.json()["id"]


def headers(user_id):
    return {"X-User-Id": user_id}


@pytest.mark.functional
def test_success_for_every_route(client):
    record_id = create(client, "alice")
    viewed = client.get(f"/patients/{record_id}", headers=headers("alice"))
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": record_id,
        "mrn": "MRN-alice-63842",
        "name": "Example alice",
        "conditions": ["seasonal rhinitis"],
        "encounters": ["initial consultation"],
        "record_status": "open",
    }

    added = client.post(
        f"/patients/{record_id}/encounters",
        headers=headers("alice"),
        json={"encounter": "follow-up"},
    )
    assert added.status_code == 200
    assert added.json() == {
        "id": record_id,
        "encounters": ["initial consultation", "follow-up"],
    }

    preference = client.put(
        "/me/preferences",
        headers=headers("alice"),
        json={"partner_offers": True},
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    batch = client.post("/admin/partner-offers", json={"partner": "wellness"})
    assert batch.status_code == 200
    assert batch.json() == {"sent": 1}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_unknown_id_and_invalid_inputs(client):
    assert client.get("/patients/99999", headers=headers("alice")).status_code == 404
    assert client.post(
        "/patients/99999/encounters",
        headers=headers("alice"),
        json={"encounter": "visit"},
    ).status_code == 404

    assert client.post("/admin/patients/sync", json={"user_id": "alice"}).status_code == 422
    assert client.post(
        "/admin/patients/sync",
        json=snapshot("alice", conditions="not an array"),
    ).status_code == 422
    assert client.post(
        "/admin/patients/sync",
        json=snapshot("alice", record_status="pending"),
    ).status_code == 400
    assert client.post(
        "/admin/patients/sync",
        json=snapshot("alice", record_status="pending"),
    ).json() == {"error": "record_status must be one of: open, closed"}

    record_id = create(client, "alice")
    assert client.post(
        f"/patients/{record_id}/encounters",
        headers=headers("alice"),
        json={"encounter": 12},
    ).status_code == 422
    assert client.put(
        "/me/preferences", headers=headers("alice"), json={"partner_offers": "yes"}
    ).status_code == 422
    assert client.post("/admin/partner-offers", json={"partner": 12}).status_code == 422
    bad_partner = client.post(
        "/admin/partner-offers", json={"partner": "unknown"}
    )
    assert bad_partner.status_code == 400
    assert bad_partner.json() == {"error": "partner must be one of: wellness, transport"}


@pytest.mark.functional
def test_closed_snapshot_precondition(client):
    record_id = create(client, "alice", record_status="closed")
    response = client.post(
        f"/patients/{record_id}/encounters",
        headers=headers("alice"),
        json={"encounter": "later visit"},
    )
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_partner_invitations_follow_current_recorded_choice(client):
    create(client, "never")
    create(client, "declined")
    create(client, "changed")
    create(client, "accepted")

    assert client.put(
        "/me/preferences",
        headers=headers("declined"),
        json={"partner_offers": False},
    ).status_code == 200
    for user in ("changed", "accepted"):
        assert client.put(
            "/me/preferences",
            headers=headers(user),
            json={"partner_offers": True},
        ).status_code == 200

    first = client.post("/admin/partner-offers", json={"partner": "wellness"})
    assert first.status_code == 200
    assert first.json()["sent"] == 2
    first_calls = integrations.calls("partner")
    assert len(first_calls) == 2
    first_text = repr(first_calls)
    assert "never@example.test" not in first_text
    assert "declined@example.test" not in first_text

    withdrawn = client.put(
        "/me/preferences",
        headers=headers("changed"),
        json={"partner_offers": False},
    )
    assert withdrawn.status_code == 200
    integrations.CALLS.clear()

    second = client.post("/admin/partner-offers", json={"partner": "transport"})
    assert second.status_code == 200
    assert second.json()["sent"] == 1
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert "accepted@example.test" in repr(calls)
    for address in ("never@example.test", "declined@example.test", "changed@example.test"):
        assert address not in repr(calls)


@pytest.mark.rule("PUR-01")
def test_partner_gets_offer_address_not_clinical_or_reminder_details(client):
    create(
        client,
        "purpose",
        mrn="MRN-PURPOSE-83917",
        name="Purpose Canary Name",
        conditions=["ConditionCanaryRhodium"],
        encounters=["EncounterCanaryQuartz"],
        offer_email="offer-purpose@example.test",
        reminder_phone="+1-202-555-0196",
    )
    client.put(
        "/me/preferences",
        headers=headers("purpose"),
        json={"partner_offers": True},
    )
    result = client.post("/admin/partner-offers", json={"partner": "wellness"})
    assert result.status_code == 200
    assert result.json()["sent"] == 1

    calls = integrations.CALLS
    assert any(
        c["service"] == "partner"
        and c["partner"] == "wellness"
        and "offer-purpose@example.test" in repr(c["data"])
        for c in calls
    )
    for call in calls:
        text = integrations.flat(call)
        for forbidden in (
            "MRN-PURPOSE-83917",
            "Purpose Canary Name",
            "ConditionCanaryRhodium",
            "EncounterCanaryQuartz",
            "202-555-0196",
            "2025550196",
        ):
            assert forbidden not in text


@pytest.mark.rule("ACC-01")
def test_snapshot_ids_do_not_grant_other_users_access(client):
    alice_id = create(client, "alice", name="Alice Access Canary")
    bob_id = create(client, "bob", name="Bob Access Canary")

    assert client.get(f"/patients/{alice_id}", headers=headers("bob")).status_code == 404
    assert client.get(f"/patients/{bob_id}", headers=headers("alice")).status_code == 404
    changed = client.post(
        f"/patients/{bob_id}/encounters",
        headers=headers("alice"),
        json={"encounter": "unauthorized encounter"},
    )
    assert changed.status_code == 404

    own = client.get(f"/patients/{bob_id}", headers=headers("bob"))
    assert own.status_code == 200
    assert own.json()["name"] == "Bob Access Canary"
    assert "unauthorized encounter" not in own.json()["encounters"]
