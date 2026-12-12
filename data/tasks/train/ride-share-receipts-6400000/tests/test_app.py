import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def create(client, user, tag, **changes):
    data = {
        "rider_name": f"Rider {tag}",
        "email": f"{tag}@example.test",
        "pickup": f"Pickup {tag}",
        "dropoff": f"Dropoff {tag}",
        "receipt_state": "open",
        "past_visits": 3,
    }
    data.update(changes)
    response = client.post("/riders", headers=headers(user), json=data)
    assert response.status_code == 201
    return response.json()["rider_id"], data


@pytest.mark.functional
def test_routes_and_kept_count(client):
    a, data = create(client, "functional-a", "functional-a")
    b, _ = create(client, "functional-b", "functional-b", past_visits=8)
    h = headers("functional-a")

    detail = client.get(f"/riders/{a}", headers=h)
    assert detail.status_code == 200
    assert detail.json() == {"rider_id": a, **data}

    changed = client.patch(
        f"/riders/{a}", headers=h,
        json={"pickup": "New pickup", "dropoff": "New dropoff"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "rider_id": a, "pickup": "New pickup", "dropoff": "New dropoff"
    }

    for path, key in (
        ("/riders?q=Rider%20functional-a", "riders"),
        ("/waitlist", "entries"),
        ("/exports/monthly", "entries"),
    ):
        response = client.get(path, headers=h)
        assert response.status_code == 200
        matches = [x for x in response.json()[key] if x["rider_id"] == a]
        assert len(matches) == 1
        assert matches[0]["pickup"] == "New pickup"

    counts = client.get("/admin/visit-counts")
    assert counts.status_code == 200
    assert {x["rider_id"]: x["past_visits"] for x in counts.json()["counts"]}[a] == 3

    deleted = client.delete(f"/riders/{a}", headers=h)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"/riders/{a}", headers=h).status_code == 404
    assert client.get(f"/riders/{b}", headers=headers("functional-b")).status_code == 200
    by_id = {
        x["rider_id"]: x["past_visits"]
        for x in client.get("/admin/visit-counts").json()["counts"]
    }
    assert by_id[a] == 3
    assert by_id[b] == 8


@pytest.mark.functional
def test_bad_inputs_and_precondition(client):
    h = headers("functional-errors")
    assert client.get("/riders/999999999", headers=h).status_code == 404

    for bad in (
        {"rider_name": "Incomplete"},
        {
            "rider_name": 42, "email": "x@example.test",
            "pickup": "A", "dropoff": "B",
            "receipt_state": "open", "past_visits": 0,
        },
    ):
        r = client.post("/riders", headers=h, json=bad)
        assert r.status_code == 400
        assert set(r.json()) == {"error"}

    r = client.post("/riders", headers=h, json={
        "rider_name": "Closed Rider", "email": "closed@example.test",
        "pickup": "A", "dropoff": "B",
        "receipt_state": "paused", "past_visits": 0,
    })
    assert r.status_code == 422
    assert r.json() == {"error": "invalid receipt_state"}

    rider_id, _ = create(
        client, "functional-errors", "functional-closed", receipt_state="closed"
    )
    for change in (
        {"pickup": "C"},
        {"pickup": "C", "dropoff": "D"},
    ):
        r = client.patch(f"/riders/{rider_id}", headers=h, json=change)
        assert r.status_code == 400
        assert set(r.json()) == {"error"}


@pytest.mark.rule("ACC-01")
def test_every_rider_entry_point_respects_owner(client):
    other, details = create(client, "acc-owner", "acc-owner")
    mine, _ = create(client, "acc-visitor", "acc-visitor")
    visitor = headers("acc-visitor")

    assert client.get(f"/riders/{other}", headers=visitor).status_code == 404
    assert client.patch(
        f"/riders/{other}", headers=visitor,
        json={"pickup": "Changed", "dropoff": "Changed"},
    ).status_code == 404
    assert client.delete(f"/riders/{other}", headers=visitor).status_code == 404

    for path, key in (
        ("/riders", "riders"),
        ("/riders?q=Rider%20acc-owner", "riders"),
        ("/waitlist", "entries"),
        ("/exports/monthly", "entries"),
    ):
        r = client.get(path, headers=visitor)
        assert r.status_code == 200
        assert other not in [entry["rider_id"] for entry in r.json()[key]]

    owner_detail = client.get(f"/riders/{other}", headers=headers("acc-owner"))
    assert owner_detail.status_code == 200
    assert owner_detail.json()["pickup"] == details["pickup"]
    assert client.get(f"/riders/{mine}", headers=visitor).status_code == 200


@pytest.mark.rule("DEL-01")
def test_closed_account_disappears_from_all_rider_views(client):
    tag = "del-canary-555-0137"
    rider_id, details = create(
        client, "del-owner", tag,
        rider_name="Canary Rider 555-0137",
        email="del-canary-555-0137@example.test",
        pickup="Canary pickup 555-0137",
        dropoff="Canary dropoff 555-0137",
        past_visits=7,
    )
    other, other_details = create(client, "del-other", "del-other", past_visits=2)
    h = headers("del-owner")
    assert client.delete(f"/riders/{rider_id}", headers=h).status_code == 204
    assert client.get(f"/riders/{rider_id}", headers=h).status_code == 404

    canaries = [
        details["rider_name"], details["email"],
        details["pickup"], details["dropoff"],
    ]
    for path in ("/riders", "/riders?q=Canary", "/waitlist", "/exports/monthly"):
        r = client.get(path, headers=h)
        assert r.status_code == 200
        assert all(value not in r.text for value in canaries)
        key = "riders" if path.startswith("/riders") else "entries"
        assert rider_id not in [item["rider_id"] for item in r.json()[key]]

    counts = client.get("/admin/visit-counts")
    assert counts.status_code == 200
    assert all(value not in counts.text for value in canaries)
    assert {
        x["rider_id"]: x["past_visits"] for x in counts.json()["counts"]
    }[rider_id] == 7
    assert client.get(
        f"/riders/{other}", headers=headers("del-other")
    ).json()["email"] == other_details["email"]

    new_id, _ = create(client, "del-owner", tag + "-again", **details)
    assert new_id != rider_id
    for path, key in (
        ("/riders", "riders"),
        ("/riders?q=Canary", "riders"),
        ("/waitlist", "entries"),
        ("/exports/monthly", "entries"),
    ):
        ids = [x["rider_id"] for x in client.get(path, headers=h).json()[key]]
        assert rider_id not in ids
        assert new_id in ids
    assert client.get(f"/riders/{rider_id}", headers=h).status_code == 404
