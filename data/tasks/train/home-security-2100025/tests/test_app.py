import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset():
    app.state.events.clear()
    app.state.cache.clear()
    app.state.prefs.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def headers(user="camera-user-a"):
    return {"X-User-Id": user}


def create(user="camera-user-a"):
    response = client.post(
        "/events",
        headers=headers(user),
        json={
            "address": "71 Cypress Lane",
            "resident_names": ["Mira Example"],
            "footage_ref": "clip-555-0102",
            "event_kind": "doorbell",
        },
    )
    assert response.status_code == 201
    assert set(response.json()) == {"event_id"}
    return response.json()["event_id"]


@pytest.mark.functional
def test_routes_and_cache_invalidation():
    event_id = create()
    path = f"/events/{event_id}"

    read = client.get(path, headers=headers())
    assert read.status_code == 200
    assert read.json() == {
        "address": "71 Cypress Lane",
        "resident_names": ["Mira Example"],
        "footage_ref": "clip-555-0102",
        "event_kind": "doorbell",
    }

    changed = client.patch(
        path, headers=headers(), json={"footage_ref": "clip-replacement"}
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "event_id": event_id,
        "footage_ref": "clip-replacement",
    }
    assert client.get(path, headers=headers()).json()["footage_ref"] == "clip-replacement"

    archived = client.post(path + "/archive", headers=headers(), json={})
    assert archived.status_code == 200
    assert archived.json() == {"event_id": event_id, "archived": True}

    preference = client.get("/preferences", headers=headers())
    assert preference.status_code == 200
    assert preference.json() == {"cache_analytics": False}

    updated = client.put(
        "/preferences", headers=headers(), json={"cache_analytics": True}
    )
    assert updated.status_code == 200
    assert updated.json() == {"cache_analytics": True}


@pytest.mark.functional
def test_input_errors_unknown_ids_and_preconditions():
    assert client.post("/events", headers=headers(), json={"address": "x"}).status_code == 400
    assert client.post(
        "/events",
        headers=headers(),
        json={
            "address": "x",
            "resident_names": "not an array",
            "footage_ref": "clip",
            "event_kind": "motion",
        },
    ).status_code == 400
    bad_kind = client.post(
        "/events",
        headers=headers(),
        json={
            "address": "x",
            "resident_names": [],
            "footage_ref": "clip",
            "event_kind": "unknown",
        },
    )
    assert bad_kind.status_code == 400
    assert bad_kind.json() == {
        "error": "event_kind must be one of: motion, doorbell"
    }

    for method, path, body in (
        ("get", "/events/99999", None),
        ("patch", "/events/99999", {"footage_ref": "x"}),
        ("post", "/events/99999/archive", {}),
    ):
        response = getattr(client, method)(path, headers=headers(), **(
            {} if body is None else {"json": body}
        ))
        assert response.status_code == 404

    event_id = create()
    path = f"/events/{event_id}"
    assert client.patch(path, headers=headers(), json={}).status_code == 400
    assert client.patch(
        path, headers=headers(), json={"footage_ref": 42}
    ).status_code == 400
    assert client.post(
        path + "/archive", headers=headers(), json=[]
    ).status_code == 400
    assert client.put(
        "/preferences", headers=headers(), json={"cache_analytics": "yes"}
    ).status_code == 400

    assert client.post(
        path + "/archive", headers=headers(), json={}
    ).status_code == 200
    assert client.patch(
        path, headers=headers(), json={"footage_ref": "new"}
    ).status_code == 409
    assert client.post(
        path + "/archive", headers=headers(), json={}
    ).status_code == 409


@pytest.mark.rule("CON-01")
def test_cache_analytics_follows_current_choice():
    event_id = create()
    path = f"/events/{event_id}"
    assert client.get("/preferences", headers=headers()).json() == {
        "cache_analytics": False
    }

    client.get(path, headers=headers())  # Fill the cache.
    client.get(path, headers=headers())  # No answer yet.
    assert integrations.calls("analytics") == []

    assert client.put(
        "/preferences", headers=headers(), json={"cache_analytics": True}
    ).status_code == 200
    client.get(path, headers=headers())
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "cache_hit",
        "properties": {"event_id": event_id},
    }]

    assert client.put(
        "/preferences", headers=headers(), json={"cache_analytics": False}
    ).status_code == 200
    assert client.get("/preferences", headers=headers()).json() == {
        "cache_analytics": False
    }
    client.get(path, headers=headers())
    client.get(path, headers=headers())
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_event_details_or_bad_input():
    event_id = create()
    path = f"/events/{event_id}"
    client.post(path + "/archive", headers=headers(), json={})

    responses = [
        client.patch(
            path, headers=headers(), json={"footage_ref": "new-555-0199"}
        ),
        client.post(path + "/archive", headers=headers(), json={}),
        client.get("/events/99999", headers=headers()),
        client.post(
            "/events",
            headers=headers(),
            json={
                "address": "x",
                "resident_names": [],
                "footage_ref": "clip",
                "event_kind": "mira@example.test",
            },
        ),
    ]
    assert [r.status_code for r in responses] == [409, 409, 404, 400]
    for response in responses:
        body = response.json()
        assert set(body) == {"error"}
        assert isinstance(body["error"], str)
        assert len(body["error"]) < 100
        text = response.text.lower()
        for value in (
            "71 cypress lane",
            "mira example",
            "clip-555-0102",
            "new-555-0199",
            "mira@example.test",
            "traceback",
        ):
            assert value not in text
