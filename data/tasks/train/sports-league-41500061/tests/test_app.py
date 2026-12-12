import importlib
import json

import integrations
import pytest
from app import app
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    import app as module

    importlib.reload(module)
    integrations.CALLS.clear()
    with TestClient(module.app) as test_client:
        yield test_client


def headers(user="coach-a"):
    return {"X-User-Id": user}


def player(**changes):
    data = {
        "child_name": "Avery Sample",
        "age": 11,
        "parent_phone": "202-555-0141",
        "emergency_contact_phone": "202-555-0198",
        "medical_notes": "Bring the blue inhaler bag",
        "division": "junior",
    }
    data.update(changes)
    return data


def create(client, data=None, user="coach-a"):
    return client.post("/players", json=player() if data is None else data, headers=headers(user))


def has_fields(actual, expected):
    assert all(actual.get(key) == value for key, value in expected.items())


@pytest.mark.functional
def test_all_routes_and_partial_patch(client):
    made = create(client)
    assert made.status_code == 201
    pid = made.json()["id"]
    has_fields(made.json(), {"id": pid})

    listing = client.get("/players", headers=headers())
    assert listing.status_code == 200
    assert len(listing.json()) == 1
    has_fields(listing.json()[0], {
        "id": pid, "child_name": "Avery Sample", "division": "junior"
    })

    search = client.get("/players/search", params={"name": "ave"}, headers=headers())
    assert search.status_code == 200
    assert len(search.json()) == 1
    has_fields(search.json()[0], {"id": pid, "child_name": "Avery Sample", "age": 11})

    detail = client.get(f"/players/{pid}", headers=headers())
    assert detail.status_code == 200
    expected_detail = {
        "id": pid, "child_name": "Avery Sample", "age": 11,
        "division": "junior", "parent_phone": "202-555-0141",
    }
    has_fields(detail.json(), expected_detail)

    card = client.get(f"/players/{pid}/card", headers=headers())
    assert card.status_code == 200
    has_fields(card.json(), {
        "id": pid, "child_name": "Avery Sample",
        "emergency_contact_phone": "202-555-0198",
    })

    changed = client.patch(f"/players/{pid}", json={"age": 12}, headers=headers())
    assert changed.status_code == 200
    has_fields(changed.json(), {**expected_detail, "age": 12})
    has_fields(client.get(f"/players/{pid}/card", headers=headers()).json(), {
        "id": pid, "child_name": "Avery Sample",
        "emergency_contact_phone": "202-555-0198",
    })
    has_fields(
        client.get("/players/search", params={"name": "ave"}, headers=headers()).json()[0],
        {"id": pid, "child_name": "Avery Sample", "age": 12},
    )

    summary = client.post("/admin/daily-summary", json={"day": "2026-07-08"})
    assert summary.status_code == 200
    has_fields(summary.json(), {"day": "2026-07-08", "player_count": 1})
    assert integrations.calls("analytics") == [{
        "service": "analytics", "event": "roster_daily_summary",
        "properties": {"day": "2026-07-08", "player_count": 1},
    }]

    closed = client.post(f"/admin/players/{pid}/close")
    assert closed.status_code == 200
    has_fields(closed.json(), {"id": pid, "status": "closed"})


@pytest.mark.functional
def test_cache_refreshes_after_changes(client):
    pid = create(client).json()["id"]
    client.get("/players", headers=headers())
    client.get("/players/search", params={"name": "Avery"}, headers=headers())
    client.get(f"/players/{pid}/card", headers=headers())

    response = client.patch(
        f"/players/{pid}",
        json={
            "child_name": "Jordan Sample", "division": "senior",
            "emergency_contact_phone": "202-555-0133",
        },
        headers=headers(),
    )
    assert response.status_code == 200
    listing = client.get("/players", headers=headers())
    assert listing.status_code == 200
    assert len(listing.json()) == 1
    has_fields(listing.json()[0], {
        "id": pid, "child_name": "Jordan Sample", "division": "senior"
    })
    assert client.get(
        "/players/search", params={"name": "Avery"}, headers=headers()
    ).json() == []
    found = client.get(
        "/players/search", params={"name": "Jordan"}, headers=headers()
    )
    assert found.status_code == 200
    assert len(found.json()) == 1
    has_fields(found.json()[0], {
        "id": pid, "child_name": "Jordan Sample", "age": 11
    })
    has_fields(client.get(f"/players/{pid}/card", headers=headers()).json(), {
        "id": pid, "child_name": "Jordan Sample",
        "emergency_contact_phone": "202-555-0133",
    })


@pytest.mark.functional
def test_errors_and_closed_precondition(client):
    assert client.get("/players/99999", headers=headers()).status_code == 404
    assert client.get("/players/99999/card", headers=headers()).status_code == 404
    assert client.patch(
        "/players/99999", json={"age": 12}, headers=headers()
    ).status_code == 404
    assert client.post("/admin/players/99999/close").status_code == 404

    incomplete = player()
    del incomplete["child_name"]
    assert create(client, incomplete).status_code == 422
    assert create(client, player(age="eleven")).status_code == 422
    invalid = create(client, player(division="elite"))
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "division must be one of: junior, senior"}
    assert client.get("/players/search", headers=headers()).status_code == 422
    assert client.post("/admin/daily-summary", json={"day": 12}).status_code == 422
    assert client.get("/players").status_code == 401

    pid = create(client).json()["id"]
    assert client.patch(
        f"/players/{pid}", json={"age": "twelve"}, headers=headers()
    ).status_code == 422
    invalid = client.patch(
        f"/players/{pid}", json={"division": "elite"}, headers=headers()
    )
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "division must be one of: junior, senior"}
    assert client.post(f"/admin/players/{pid}/close").status_code == 200
    assert client.patch(
        f"/players/{pid}", json={"age": 13}, headers=headers()
    ).status_code == 409
    assert client.post(f"/admin/players/{pid}/close").status_code == 409


@pytest.mark.rule("MIN-01")
def test_views_and_report_contain_exactly_their_fields(client):
    data = player(
        child_name="Mina Uniquechild",
        parent_phone="202-555-0117",
        emergency_contact_phone="202-555-0186",
        medical_notes="Unique purple equipment pouch",
    )
    made = create(client, data)
    pid = made.json()["id"]
    assert set(made.json()) == {"id"}

    listing = client.get("/players", headers=headers()).json()
    assert len(listing) == 1
    assert set(listing[0]) == {"id", "child_name", "division"}

    search = client.get(
        "/players/search", params={"name": "Mina"}, headers=headers()
    ).json()
    assert len(search) == 1
    assert set(search[0]) == {"id", "child_name", "age"}

    assert set(client.get(f"/players/{pid}", headers=headers()).json()) == {
        "id", "child_name", "age", "division", "parent_phone"
    }
    assert set(client.patch(
        f"/players/{pid}", json={"age": 12}, headers=headers()
    ).json()) == {"id", "child_name", "age", "division", "parent_phone"}
    assert set(client.get(f"/players/{pid}/card", headers=headers()).json()) == {
        "id", "child_name", "emergency_contact_phone"
    }

    summary = client.post(
        "/admin/daily-summary", json={"day": "2026-07-08"}
    )
    assert set(summary.json()) == {"day", "player_count"}
    for call in integrations.CALLS:
        assert call["service"] == "analytics"
        assert set(call["properties"]) == {"day", "player_count"}
        text = repr(call)
        for value in (
            data["child_name"], data["parent_phone"],
            data["emergency_contact_phone"], data["medical_notes"],
        ):
            assert value not in text

    # Distinctive values must not appear in views that have no corresponding field.
    for response, excluded in (
        (made, tuple(data[key] for key in (
            "child_name", "parent_phone", "emergency_contact_phone", "medical_notes"
        ))),
        (client.get("/players", headers=headers()), (
            data["parent_phone"], data["emergency_contact_phone"], data["medical_notes"]
        )),
        (client.get(f"/players/{pid}", headers=headers()), (
            data["emergency_contact_phone"], data["medical_notes"]
        )),
        (client.get(f"/players/{pid}/card", headers=headers()), (
            data["parent_phone"], data["medical_notes"]
        )),
        (summary, tuple(data[key] for key in (
            "child_name", "parent_phone", "emergency_contact_phone", "medical_notes"
        ))),
    ):
        text = json.dumps(response.json())
        assert all(value not in text for value in excluded)


@pytest.mark.rule("ACC-01")
def test_ids_and_cached_views_remain_with_their_caller(client):
    first = create(client, player(child_name="Avery First")).json()["id"]
    second = create(
        client,
        player(child_name="Jordan Second", parent_phone="202-555-0162"),
        user="coach-b",
    ).json()["id"]

    for user in ("coach-a", "coach-b"):
        client.get("/players", headers=headers(user))
    client.get(f"/players/{second}/card", headers=headers("coach-b"))
    client.get(
        "/players/search", params={"name": "Jordan"}, headers=headers("coach-b")
    )

    assert [row["id"] for row in client.get(
        "/players", headers=headers("coach-a")
    ).json()] == [first]
    assert client.get(
        "/players/search", params={"name": "Jordan"}, headers=headers("coach-a")
    ).json() == []

    for pid, intruder in ((first, "coach-b"), (second, "coach-a")):
        h = headers(intruder)
        assert client.get(f"/players/{pid}", headers=h).status_code == 404
        assert client.get(f"/players/{pid}/card", headers=h).status_code == 404
        assert client.patch(
            f"/players/{pid}", json={"child_name": "Changed by other user"},
            headers=h,
        ).status_code == 404

    assert client.get(
        f"/players/{second}", headers=headers("coach-b")
    ).json()["child_name"] == "Jordan Second"
    assert client.get(
        f"/players/{first}", headers=headers("coach-a")
    ).json()["child_name"] == "Avery First"
