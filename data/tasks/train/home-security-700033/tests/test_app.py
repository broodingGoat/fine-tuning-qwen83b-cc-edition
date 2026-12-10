import logging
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


def user():
    return "home-" + uuid.uuid4().hex


def headers(who):
    return {"X-User-Id": who}


def event(tag):
    return {
        "property_address": f"88 Cedar Lane {tag}",
        "resident_names": [f"Morgan {tag}", f"Riley {tag}"],
        "camera_label": f"Porch {tag}",
        "occurred_at": "2026-12-09T21:15:00Z",
        "event_kind": "motion",
        "footage_ref": f"footage-{tag}-0472",
        "incident_notes": f"Parcel beside blue planter {tag}",
        "resident_contact_email": f"morgan-{tag}@example.test",
        "contact_phone": "202-555-0147",
    }


def create(client, who, data):
    response = client.post("/events", headers=headers(who), json=data)
    assert response.status_code == 201, response.text
    return response.json()["event_id"]


@pytest.mark.functional
def test_event_view_and_camera_aggregate(client):
    who = user()
    first = event(uuid.uuid4().hex[:8])
    first_id = create(client, who, first)
    second = {**first, "event_kind": "person", "footage_ref": "footage-second-8163"}
    create(client, who, second)
    other_camera = {**first, "camera_label": "Garage", "event_kind": "vehicle"}
    create(client, who, other_camera)

    view = client.get(f"/events/{first_id}", headers=headers(who))
    assert view.status_code == 200
    assert view.json() == {"event_id": first_id, **first}

    aggregate = client.get(f"/events/{first_id}/aggregate", headers=headers(who))
    assert aggregate.status_code == 200
    assert aggregate.json() == {
        "camera_label": first["camera_label"],
        "event_count": 2,
        "by_kind": {"motion": 1, "person": 1},
    }


@pytest.mark.functional
def test_preference_round_trip(client):
    who = user()
    assert client.get("/preferences", headers=headers(who)).json() == {
        "analytics_enabled": None
    }
    for value in (True, False):
        response = client.put(
            "/preferences", headers=headers(who), json={"analytics_enabled": value}
        )
        assert response.status_code == 200
        assert response.json() == {"analytics_enabled": value}
        assert client.get("/preferences", headers=headers(who)).json() == {
            "analytics_enabled": value
        }


@pytest.mark.rule("CON-01")
def test_analytics_respects_unset_and_withdrawn_preference(client):
    who = user()
    event_id = create(client, who, event(uuid.uuid4().hex[:8]))

    assert client.get(f"/events/{event_id}/aggregate", headers=headers(who)).status_code == 200
    assert integrations.calls("analytics") == []

    client.put("/preferences", headers=headers(who), json={"analytics_enabled": True})
    assert client.get(f"/events/{event_id}/aggregate", headers=headers(who)).status_code == 200
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "camera_aggregate_viewed",
            "properties": {"event_count": 1},
        }
    ]

    client.put("/preferences", headers=headers(who), json={"analytics_enabled": False})
    assert client.get("/preferences", headers=headers(who)).json() == {
        "analytics_enabled": False
    }
    assert client.get(f"/events/{event_id}/aggregate", headers=headers(who)).status_code == 200
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("ACC-01")
def test_other_home_cannot_use_event_id_as_aggregate_entry_point(client):
    owner, stranger = user(), user()
    distinctive = event(uuid.uuid4().hex[:8])
    event_id = create(client, owner, distinctive)
    own_id = create(client, stranger, event(uuid.uuid4().hex[:8]))

    assert client.get(f"/events/{own_id}", headers=headers(stranger)).status_code == 200
    for path in (f"/events/{event_id}", f"/events/{event_id}/aggregate"):
        response = client.get(path, headers=headers(stranger))
        assert response.status_code in (403, 404)
        assert distinctive["camera_label"] not in response.text
        assert distinctive["property_address"] not in response.text


@pytest.mark.rule("LOG-01")
def test_event_values_stay_out_of_logs_and_console(client, caplog, capsys):
    for name in list(logging.Logger.manager.loggerDict):
        logging.getLogger(name).setLevel(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    who = user()
    data = event(uuid.uuid4().hex[:8])
    event_id = create(client, who, data)
    client.get(f"/events/{event_id}", headers=headers(who))
    client.put("/preferences", headers=headers(who), json={"analytics_enabled": True})
    client.get(f"/events/{event_id}/aggregate", headers=headers(who))

    console = capsys.readouterr()
    output = "\n".join(record.getMessage() for record in caplog.records)
    output += console.out + console.err
    values = [
        data["property_address"],
        *data["resident_names"],
        data["camera_label"],
        data["footage_ref"],
        data["incident_notes"],
        data["resident_contact_email"],
        data["contact_phone"],
    ]
    for value in values:
        assert value not in output
    assert "2025550147" not in "".join(c for c in output if c.isdigit())
