import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset_app():
    app.state.bookings.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def booking(**changes):
    data = {
        "guest_name": "Avery Example",
        "passport_number": "FAKE-PASSPORT-7319",
        "date_of_birth": "1991-04-17",
        "booking_kind": "flight",
        "destination": "Oslo",
        "booking_status": "draft",
    }
    data.update(changes)
    return data


def create(client, user="avery", **changes):
    response = client.post("/bookings", json=booking(**changes), headers=headers(user))
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes(client):
    record_id = create(client)
    assert isinstance(record_id, int)

    found = client.post(
        "/bookings/search", json={"destination": "Oslo"}, headers=headers("avery")
    )
    assert found.status_code == 200
    listing = {
        "id": record_id,
        "guest_name": "Avery Example",
        "booking_kind": "flight",
        "destination": "Oslo",
        "booking_status": "draft",
    }
    assert found.json() == {"bookings": [listing]}

    detail = client.get(f"/bookings/{record_id}", headers=headers("avery"))
    assert detail.status_code == 200
    assert detail.json() == {"id": record_id, **booking()}

    changed = client.patch(
        f"/bookings/{record_id}",
        json={"destination": "Lima"},
        headers=headers("avery"),
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": record_id, "destination": "Lima"}

    staff = client.post("/admin/bookings/search", json={"destination": "Lima"})
    assert staff.status_code == 200
    assert staff.json() == {
        "bookings": [{**listing, "destination": "Lima"}]
    }

    deleted = client.delete(f"/bookings/{record_id}", headers=headers("avery"))
    assert deleted.status_code == 204
    assert deleted.content == b""


@pytest.mark.functional
def test_unknown_id(client):
    assert client.get("/bookings/98765", headers=headers("avery")).status_code == 404
    assert client.patch(
        "/bookings/98765", json={"destination": "Rome"}, headers=headers("avery")
    ).status_code == 404
    assert client.delete(
        "/bookings/98765", headers=headers("avery")
    ).status_code == 404


@pytest.mark.functional
def test_missing_and_wrong_types(client):
    assert client.post("/bookings", json={}, headers=headers("avery")).status_code == 422
    assert client.post(
        "/bookings", json=booking(date_of_birth=123), headers=headers("avery")
    ).status_code == 422
    record_id = create(client)
    assert client.post(
        "/bookings/search", json={}, headers=headers("avery")
    ).status_code == 422
    assert client.post(
        "/admin/bookings/search", json={"destination": 123}
    ).status_code == 422
    assert client.patch(
        f"/bookings/{record_id}",
        json={"destination": False},
        headers=headers("avery"),
    ).status_code == 422


@pytest.mark.functional
def test_restricted_values_and_precondition(client):
    bad_kind = client.post(
        "/bookings", json=booking(booking_kind="train"), headers=headers("avery")
    )
    assert bad_kind.status_code == 400
    assert bad_kind.json() == {
        "error": "booking_kind must be one of: flight, hotel"
    }

    bad_status = client.post(
        "/bookings", json=booking(booking_status="pending"), headers=headers("avery")
    )
    assert bad_status.status_code == 400
    assert bad_status.json() == {
        "error": "booking_status must be one of: draft, confirmed"
    }

    record_id = create(client, booking_status="confirmed")
    response = client.patch(
        f"/bookings/{record_id}",
        json={"destination": "Rome"},
        headers=headers("avery"),
    )
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("ACC-01")
def test_booking_ids_and_search_are_scoped_to_caller(client):
    record_id = create(
        client,
        user="avery",
        guest_name="Avery Example",
        passport_number="FAKE-PASSPORT-7319",
        destination="Unique-Avery-Trip",
    )

    other_search = client.post(
        "/bookings/search",
        json={"destination": "Unique-Avery-Trip"},
        headers=headers("blair"),
    )
    assert other_search.status_code == 200
    assert other_search.json() == {"bookings": []}

    assert client.get(
        f"/bookings/{record_id}", headers=headers("blair")
    ).status_code == 404
    assert client.patch(
        f"/bookings/{record_id}",
        json={"destination": "Changed-By-Blair"},
        headers=headers("blair"),
    ).status_code == 404
    assert client.delete(
        f"/bookings/{record_id}", headers=headers("blair")
    ).status_code == 404

    original = client.get(f"/bookings/{record_id}", headers=headers("avery"))
    assert original.status_code == 200
    assert original.json()["destination"] == "Unique-Avery-Trip"


@pytest.mark.rule("DEL-01")
def test_deleted_booking_disappears_from_every_search(client):
    record_id = create(
        client,
        destination="Unique-Deleted-Trip",
        guest_name="Casey Example",
        passport_number="FAKE-PASSPORT-8842",
    )
    removed = client.delete(f"/bookings/{record_id}", headers=headers("avery"))
    assert removed.status_code == 204

    assert client.get(
        f"/bookings/{record_id}", headers=headers("avery")
    ).status_code == 404
    own = client.post(
        "/bookings/search",
        json={"destination": "Unique-Deleted-Trip"},
        headers=headers("avery"),
    )
    staff = client.post(
        "/admin/bookings/search", json={"destination": "Unique-Deleted-Trip"}
    )
    assert own.status_code == staff.status_code == 200
    assert own.json() == {"bookings": []}
    assert staff.json() == {"bookings": []}
