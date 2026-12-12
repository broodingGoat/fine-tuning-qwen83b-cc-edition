import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def fresh():
    integrations.CALLS.clear()
    app.state.riders = {}
    app.state.waitlist = []
    app.state.monthly = []
    app.state.next_rider = 1
    app.state.next_entry = 1
    for name in ("", "app", "uvicorn", "fastapi"):
        logging.getLogger(name).setLevel(logging.DEBUG)


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def register(client, user, suffix):
    response = client.post(
        "/riders",
        headers=headers(user),
        json={
            "rider_name": f"Rider {suffix}",
            "email": f"{suffix}@example.test",
            "pickup": f"{suffix} pickup",
            "dropoff": f"{suffix} dropoff",
        },
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def visit(client, user, rider_id):
    return client.post(
        f"/riders/{rider_id}/visits",
        headers=headers(user),
        json={"trip_kind": "city"},
    )


def wait(client, user, rider_id):
    return client.post(
        f"/riders/{rider_id}/waitlist",
        headers=headers(user),
        json={"trip_kind": "airport"},
    )


@pytest.mark.functional
def test_all_routes_and_retained_count(client):
    alice = register(client, "alice", "alice")
    bob = register(client, "bob", "bob")

    detail = client.get(f"/riders/{alice}", headers=headers("alice"))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": alice,
        "rider_name": "Rider alice",
        "email": "alice@example.test",
        "pickup": "alice pickup",
        "dropoff": "alice dropoff",
        "past_visits": 0,
    }

    found = client.get(
        "/riders/search",
        headers=headers("alice"),
        params={"email": "alice@example.test"},
    )
    assert found.status_code == 200
    assert found.json() == {
        "riders": [
            {"id": alice, "rider_name": "Rider alice", "email": "alice@example.test"}
        ]
    }

    completed = visit(client, "alice", alice)
    assert completed.status_code == 200
    assert completed.json() == {"id": alice, "past_visits": 1}

    added = wait(client, "alice", alice)
    assert added.status_code == 200
    entry_id = added.json()["id"]
    assert set(added.json()) == {"id"}

    entries = client.get(f"/riders/{alice}/waitlist", headers=headers("alice"))
    assert entries.status_code == 200
    assert entries.json() == {
        "entries": [{
            "id": entry_id,
            "trip_kind": "airport",
            "rider_name": "Rider alice",
            "email": "alice@example.test",
            "pickup": "alice pickup",
            "dropoff": "alice dropoff",
        }]
    }

    exported = client.get("/admin/monthly-export")
    assert exported.status_code == 200
    assert {
        "rider_id": alice,
        "rider_name": "Rider alice",
        "email": "alice@example.test",
        "pickup": "alice pickup",
        "dropoff": "alice dropoff",
        "past_visits": 1,
    } in exported.json()["rows"]

    deleted = client.delete(f"/riders/{alice}", headers=headers("alice"))
    assert deleted.status_code == 200
    assert deleted.json() == {"id": alice, "status": "deleted"}
    assert client.get(f"/riders/{alice}", headers=headers("alice")).status_code == 404
    assert client.get(f"/riders/{bob}", headers=headers("bob")).json()["email"] == "bob@example.test"

    rows = client.get("/admin/monthly-export").json()["rows"]
    assert {"past_visits": 1} in rows
    assert any(row.get("rider_id") == bob and row["past_visits"] == 0 for row in rows)


@pytest.mark.functional
def test_bad_requests(client):
    rider_id = register(client, "one", "one")
    assert client.get("/riders/987654", headers=headers("one")).status_code == 404
    assert client.post("/riders", headers=headers("one"), json={"email": 12}).status_code == 400
    assert client.get("/riders/search", headers=headers("one")).status_code == 400

    assert client.post(
        f"/riders/{rider_id}/visits",
        headers=headers("one"),
        json={"trip_kind": 12},
    ).status_code == 400
    invalid = client.post(
        f"/riders/{rider_id}/visits",
        headers=headers("one"),
        json={"trip_kind": "sea"},
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid trip_kind"}

    assert wait(client, "one", rider_id).status_code == 400
    assert client.post(
        f"/riders/{rider_id}/waitlist", headers=headers("one"), json={}
    ).status_code == 400
    invalid_wait = client.post(
        f"/riders/{rider_id}/waitlist",
        headers=headers("one"),
        json={"trip_kind": "sea"},
    )
    assert invalid_wait.status_code == 422
    assert invalid_wait.json() == {"error": "invalid trip_kind"}

    assert visit(client, "one", 987654).status_code == 404
    assert wait(client, "one", 987654).status_code == 404
    assert client.get("/riders/987654/waitlist", headers=headers("one")).status_code == 404
    assert client.delete("/riders/987654", headers=headers("one")).status_code == 404


@pytest.mark.rule("DEL-01")
def test_deletion_across_read_paths_and_new_registration(client):
    canary = "Copper Finch 555-0108"
    email = "copper-finch@example.test"
    signup = {
        "rider_name": canary,
        "email": email,
        "pickup": "Canary Quay 555-0199",
        "dropoff": "Canary Pier 555-0177",
    }
    response = client.post("/riders", headers=headers("owner"), json=signup)
    assert response.status_code == 200
    rider_id = response.json()["id"]

    assert visit(client, "owner", rider_id).status_code == 200
    assert visit(client, "owner", rider_id).status_code == 200
    assert wait(client, "owner", rider_id).status_code == 200
    assert client.delete(f"/riders/{rider_id}", headers=headers("owner")).status_code == 200

    assert client.get(f"/riders/{rider_id}", headers=headers("owner")).status_code == 404
    assert client.get(f"/riders/{rider_id}/waitlist", headers=headers("owner")).status_code == 404

    found = client.get(
        "/riders/search", headers=headers("owner"), params={"email": email}
    )
    assert found.status_code == 200
    assert found.json() == {"riders": []}

    export = client.get("/admin/monthly-export")
    assert export.status_code == 200
    assert {"past_visits": 2} in export.json()["rows"]
    for value in signup.values():
        assert value not in str(found.json())
        assert value not in str(export.json())

    new_response = client.post("/riders", headers=headers("owner"), json=signup)
    assert new_response.status_code == 200
    new_id = new_response.json()["id"]
    assert new_id != rider_id
    assert client.get(
        f"/riders/{new_id}", headers=headers("owner")
    ).json()["past_visits"] == 0
    assert client.get(
        f"/riders/{new_id}/waitlist", headers=headers("owner")
    ).json() == {"entries": []}
    assert client.get(
        "/riders/search", headers=headers("owner"), params={"email": email}
    ).json()["riders"] == [{"id": new_id, "rider_name": canary, "email": email}]
    rows = client.get("/admin/monthly-export").json()["rows"]
    assert {"past_visits": 2} in rows
    assert len([row for row in rows if row.get("email") == email]) == 1


@pytest.mark.rule("ACC-01")
def test_every_rider_path_observes_ownership(client):
    first = register(client, "first", "first")
    second = register(client, "second", "second")
    assert visit(client, "second", second).status_code == 200
    assert wait(client, "second", second).status_code == 200

    assert client.get(f"/riders/{second}", headers=headers("first")).status_code == 404
    assert client.get(f"/riders/{second}/waitlist", headers=headers("first")).status_code == 404
    assert visit(client, "first", second).status_code == 404
    assert wait(client, "first", second).status_code == 404
    assert client.delete(f"/riders/{second}", headers=headers("first")).status_code == 404
    assert client.get(
        "/riders/search",
        headers=headers("first"),
        params={"email": "second@example.test"},
    ).json() == {"riders": []}

    assert client.get(f"/riders/{first}", headers=headers("first")).status_code == 200
    assert client.get(
        f"/riders/{second}", headers=headers("second")
    ).json()["past_visits"] == 1
    assert len(client.get(
        f"/riders/{second}/waitlist", headers=headers("second")
    ).json()["entries"]) == 1
