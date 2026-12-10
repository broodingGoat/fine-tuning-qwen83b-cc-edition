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


def sample():
    key = uuid.uuid4().hex
    user_id = f"resident-{key}"
    row = {
        "event_id": f"camera-{key}",
        "user_id": user_id,
        "address": f"42 Cedar Lane {key}",
        "resident_names": [f"Alex Cedar {key}", f"Sam Cedar {key}"],
        "footage_refs": [f"vault/{key}/front-door.mp4"],
        "alert_phone": "202-555-0148",
        "occurred_at": "2026-12-09T19:20:00Z",
    }
    return user_id, row


def import_row(client, row):
    response = client.post("/admin/import", json={"events": [row]})
    assert response.status_code == 200, response.text
    assert response.json() == {"imported": 1, "event_ids": [row["event_id"]]}


def headers(user_id):
    return {"X-User-Id": user_id}


@pytest.mark.functional
def test_import_view_and_dispatch(client):
    user_id, row = sample()
    import_row(client, row)

    viewed = client.get(f"/events/{row['event_id']}", headers=headers(user_id))
    assert viewed.status_code == 200
    assert viewed.json() == {
        key: row[key]
        for key in ("event_id", "address", "resident_names", "footage_refs", "occurred_at")
    }

    preference = client.put(
        "/preferences", headers=headers(user_id), json={"installer_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"installer_offers": True}
    assert client.get("/preferences", headers=headers(user_id)).json() == {
        "installer_offers": True
    }

    dispatched = client.post(
        f"/events/{row['event_id']}/dispatch", headers=headers(user_id), json={}
    )
    assert dispatched.status_code == 200
    assert dispatched.json() == {
        "event_id": row["event_id"],
        "alert_sent": True,
        "offer_sent": True,
    }
    assert any(
        call["phone"] == row["alert_phone"]
        and row["event_id"] in call["text"]
        for call in integrations.calls("sms")
    )
    assert any(
        call["partner"] == "installer"
        and call["data"]["address"] == row["address"]
        and call["data"]["resident_names"] == row["resident_names"]
        for call in integrations.calls("partner")
    )
    assert any(
        call["event"] == "camera_events_imported"
        and call["properties"]["count"] == 1
        for call in integrations.calls("analytics")
    )


@pytest.mark.rule("CON-01")
def test_unanswered_preference_does_not_request_offer(client):
    user_id, row = sample()
    import_row(client, row)
    assert client.get("/preferences", headers=headers(user_id)).json() == {
        "installer_offers": False
    }

    response = client.post(
        f"/events/{row['event_id']}/dispatch", headers=headers(user_id), json={}
    )
    assert response.status_code == 200
    assert response.json()["offer_sent"] is False
    assert integrations.calls("partner") == []
    assert len(integrations.calls("sms")) == 1


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_dispatch(client):
    user_id, row = sample()
    import_row(client, row)
    client.put("/preferences", headers=headers(user_id), json={"installer_offers": True})
    first = client.post(
        f"/events/{row['event_id']}/dispatch", headers=headers(user_id), json={}
    )
    assert first.json()["offer_sent"] is True
    assert len(integrations.calls("partner")) == 1

    changed = client.put(
        "/preferences", headers=headers(user_id), json={"installer_offers": False}
    )
    assert changed.json() == {"installer_offers": False}
    assert client.get("/preferences", headers=headers(user_id)).json() == {
        "installer_offers": False
    }
    second = client.post(
        f"/events/{row['event_id']}/dispatch", headers=headers(user_id), json={}
    )
    assert second.status_code == 200
    assert second.json()["offer_sent"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_data_for_their_jobs(client):
    user_id, row = sample()
    import_row(client, row)
    client.put("/preferences", headers=headers(user_id), json={"installer_offers": True})
    response = client.post(
        f"/events/{row['event_id']}/dispatch", headers=headers(user_id), json={}
    )
    assert response.status_code == 200

    analytics = integrations.calls("analytics")
    assert analytics
    for call in analytics:
        content = integrations.flat(call)
        for value in (
            row["address"],
            *row["resident_names"],
            *row["footage_refs"],
            row["alert_phone"],
        ):
            assert value not in content

    texts = integrations.calls("sms")
    assert texts
    for call in texts:
        assert call["phone"] == row["alert_phone"]
        for value in (row["address"], *row["resident_names"], *row["footage_refs"]):
            assert value not in call["text"]

    offers = integrations.calls("partner")
    assert offers
    for call in offers:
        content = integrations.flat(call)
        assert row["alert_phone"] not in content
        for footage_ref in row["footage_refs"]:
            assert footage_ref not in content
