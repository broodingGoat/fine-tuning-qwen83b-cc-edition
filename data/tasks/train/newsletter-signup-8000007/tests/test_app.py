import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def reset():
    app.state.store.clear()
    app.state.store.update(next_id=1, subscribers={}, waitlist={}, monthly_export={}, counts={})
    integrations.CALLS.clear()


def user(uid="writer-1"):
    return {"X-User-Id": uid}


def create(name="Ada Example", email="ada@example.test", interests=None,
           delivery_state="active", uid="writer-1"):
    response = client.post(
        "/subscribers",
        headers=user(uid),
        json={
            "name": name,
            "email": email,
            "interests": ["science"] if interests is None else interests,
            "delivery_state": delivery_state,
        },
    )
    assert response.status_code == 201
    assert response.json().keys() == {"id"}
    return response.json()["id"]


def error_shape(response):
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_routes_and_counts():
    first = create()
    second = create("Bea Example", "bea@example.test", ["design"])

    detail = client.get(f"/subscribers/{first}", headers=user())
    assert detail.status_code == 200
    assert detail.json() == {
        "id": first, "name": "Ada Example", "email": "ada@example.test",
        "interests": ["science"], "delivery_state": "active", "past_visits": 0,
    }

    listed = client.get("/subscribers", headers=user())
    assert listed.status_code == 200
    assert [(r["id"], r["name"]) for r in listed.json()["subscribers"]] == [
        (first, "Ada Example"), (second, "Bea Example"),
    ]

    found = client.get("/subscribers/search", params={"name": "aDa"}, headers=user())
    assert found.status_code == 200
    assert [(r["id"], r["name"]) for r in found.json()["subscribers"]] == [
        (first, "Ada Example"),
    ]

    visit = client.post(f"/subscribers/{first}/visits", headers=user(), json={"visits": 3})
    assert visit.status_code == 200
    assert visit.json() == {"id": first, "past_visits": 3}

    counts = client.get(f"/visit-counts/{first}", headers=user())
    assert counts.status_code == 200
    assert counts.json() == {"subscriber_id": first, "past_visits": 3}

    waitlist = client.get("/admin/waitlist")
    assert waitlist.status_code == 200
    assert [(r["id"], r["name"]) for r in waitlist.json()["subscribers"]] == [
        (first, "Ada Example"), (second, "Bea Example"),
    ]

    exported = client.get("/admin/monthly-export")
    assert exported.status_code == 200
    assert [
        (r["id"], r["name"], r["email"], r["interests"])
        for r in exported.json()["subscribers"]
    ] == [
        (first, "Ada Example", "ada@example.test", ["science"]),
        (second, "Bea Example", "bea@example.test", ["design"]),
    ]

    deleted = client.delete(f"/subscribers/{first}", headers=user())
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/subscribers/{first}", headers=user()).status_code == 404
    assert client.get(f"/subscribers/{second}", headers=user()).json()["name"] == "Bea Example"
    retained = client.get(f"/visit-counts/{first}", headers=user())
    assert retained.status_code == 200
    assert retained.json() == {"subscriber_id": first, "past_visits": 3}


@pytest.mark.functional
def test_invalid_requests():
    for path in ("/subscribers/999999", "/visit-counts/999999"):
        response = client.get(path, headers=user())
        assert response.status_code == 404
        error_shape(response)

    response = client.delete("/subscribers/999999", headers=user())
    assert response.status_code == 404
    error_shape(response)

    for body in (
        {"name": "Ada", "email": "ada@example.test", "interests": ["news"]},
        {"name": "Ada", "email": 42, "interests": ["news"], "delivery_state": "active"},
        {"name": "Ada", "email": "ada@example.test", "interests": [4],
         "delivery_state": "active"},
    ):
        response = client.post("/subscribers", headers=user(), json=body)
        assert response.status_code == 422
        error_shape(response)

    response = client.post("/subscribers", headers=user(), json={
        "name": "Ada", "email": "ada@example.test", "interests": [],
        "delivery_state": "weekly",
    })
    assert response.status_code == 400
    assert response.json() == {"error": "delivery_state must be one of: active, paused"}

    response = client.get("/subscribers/search", headers=user())
    assert response.status_code == 422
    error_shape(response)

    paused = create(delivery_state="paused")
    for body in ({}, {"visits": "3"}, {"visits": True}, {"visits": 0}):
        response = client.post(f"/subscribers/{paused}/visits", headers=user(), json=body)
        assert response.status_code == 422
        error_shape(response)

    response = client.post(f"/subscribers/{paused}/visits", headers=user(), json={"visits": 1})
    assert response.status_code == 409
    error_shape(response)


@pytest.mark.rule("DEL-01")
def test_deleted_details_do_not_reappear_in_any_view():
    old_name = "CanaryWren Unique"
    old_email = "canary-wren@example.test"
    old_interest = "canary-interest-8472"
    victim = create(old_name, old_email, [old_interest])
    other = create("Remaining Reader", "remaining@example.test", ["design"])
    assert client.post(f"/subscribers/{victim}/visits", headers=user(),
                       json={"visits": 7}).status_code == 200
    assert client.delete(f"/subscribers/{victim}", headers=user()).json() == {"deleted": True}
    assert client.get(f"/subscribers/{victim}", headers=user()).status_code == 404
    assert client.get(f"/visit-counts/{victim}", headers=user()).json() == {
        "subscriber_id": victim, "past_visits": 7,
    }
    assert client.get(f"/subscribers/{other}", headers=user()).json()["name"] == "Remaining Reader"

    responses = [
        client.get("/subscribers", headers=user()),
        client.get("/subscribers/search", params={"name": "Canary"}, headers=user()),
        client.get("/subscribers/search", params={"name": ""}, headers=user()),
        client.get("/admin/waitlist"),
        client.get("/admin/monthly-export"),
        client.get(f"/visit-counts/{victim}", headers=user()),
    ]
    for response in responses:
        assert response.status_code == 200
        for canary in (old_name, old_email, old_interest):
            assert canary not in response.text
    assert responses[1].json() == {"subscribers": []}
    assert responses[5].json()["past_visits"] == 7

    replacement = create(old_name, old_email, [old_interest])
    assert replacement != victim
    assert client.get(f"/visit-counts/{replacement}", headers=user()).json()["past_visits"] == 0
    assert client.get(f"/visit-counts/{victim}", headers=user()).json()["past_visits"] == 7
    assert client.get(f"/subscribers/{victim}", headers=user()).status_code == 404
    for path in ("/subscribers", "/admin/waitlist", "/admin/monthly-export"):
        rows = client.get(path, headers=user()).json()["subscribers"]
        assert all(row["id"] != victim for row in rows)
        assert sum(row["id"] == replacement for row in rows) == 1
    matches = client.get("/subscribers/search", params={"name": "Canary"},
                         headers=user()).json()["subscribers"]
    assert [row["id"] for row in matches] == [replacement]


@pytest.mark.rule("MIN-01")
def test_each_view_returns_its_requested_fields_only():
    ident = create("Minimal Reader", "minimal-reader@example.test",
                   ["unlisted-interest"])
    views = [
        ("/subscribers", {"id", "name"}),
        ("/subscribers/search?name=Minimal", {"id", "name"}),
        ("/admin/waitlist", {"id", "name"}),
        ("/admin/monthly-export", {"id", "name", "email", "interests"}),
    ]
    for path, fields in views:
        response = client.get(path, headers=user())
        assert response.status_code == 200
        assert set(response.json()) == {"subscribers"}
        row = next(row for row in response.json()["subscribers"] if row["id"] == ident)
        assert set(row) == fields

    detail = client.get(f"/subscribers/{ident}", headers=user())
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "id", "name", "email", "interests", "delivery_state", "past_visits",
    }
    count = client.get(f"/visit-counts/{ident}", headers=user())
    assert count.status_code == 200
    assert set(count.json()) == {"subscriber_id", "past_visits"}
