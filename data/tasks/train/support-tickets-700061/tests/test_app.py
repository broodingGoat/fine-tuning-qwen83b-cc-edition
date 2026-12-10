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
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def make_ticket(client, headers, **changes):
    payload = {
        "name": "Avery Example",
        "email": "avery@example.test",
        "order_id": "ORDER-555-1042",
        "message": "The parcel arrived with a cracked lid.",
        "day": "2026-12-10",
    }
    payload.update(changes)
    response = client.post("/tickets", json=payload, headers=headers)
    assert response.status_code == 200
    return response.json(), payload


@pytest.mark.functional
def test_create_detail_and_daily_aggregate(client):
    headers = user()
    first, payload = make_ticket(client, headers)
    second, _ = make_ticket(
        client, headers, order_id="ORDER-555-1042", email="other@example.test"
    )
    make_ticket(client, headers, order_id="ORDER-555-2043", day="2026-12-11")

    detail = client.get(f"/tickets/{first['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {"id": first["id"], **payload}
    assert second["id"] != first["id"]

    report = client.post("/admin/analytics", json={"day": "2026-12-10"})
    assert report.status_code == 200
    assert report.json() == {
        "day": "2026-12-10",
        "ticket_count": 2,
        "distinct_orders": 1,
    }
    assert integrations.calls("analytics")[0]["properties"] == {
        "ticket_id": first["id"],
        "day": "2026-12-10",
    }


@pytest.mark.functional
def test_customers_have_separate_ticket_views(client):
    a, b = user(), user()
    created, _ = make_ticket(client, a)
    assert client.get("/tickets", headers=b).json() == []
    assert client.get(f"/tickets/{created['id']}", headers=b).status_code == 404
    assert client.get("/my-data", headers=b).json() == {
        "user_id": b["X-User-Id"],
        "tickets": [],
        "shared_with": [],
    }


@pytest.mark.rule("MIN-01")
def test_ticket_list_is_a_compact_index(client):
    headers = user()
    created, payload = make_ticket(
        client,
        headers,
        name="Mira Sample",
        email="mira@example.test",
        message="Please replace the missing adapter.",
    )
    response = client.get("/tickets", headers=headers)
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": created["id"],
            "order_id": payload["order_id"],
            "day": payload["day"],
        }
    ]


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_tickets_have_generic_errors(client):
    headers = user()
    bad = client.post(
        "/tickets",
        headers=headers,
        json={
            "name": "Avery Example",
            "email": "avery@example.test",
            "order_id": "ORDER-555-1042",
            "message": "Damaged parcel",
            "day": "canary-555-9191@example.test",
        },
    )
    assert bad.status_code == 422
    text = bad.text.lower()
    assert "canary-555-9191@example.test" not in text
    assert "traceback" not in text

    missing = client.get("/tickets/999999999", headers=headers)
    assert missing.status_code == 404
    assert "traceback" not in missing.text.lower()


@pytest.mark.rule("TRN-01")
def test_my_data_includes_full_tickets_and_analytics_destination(client):
    headers = user()
    created, payload = make_ticket(client, headers)
    result = client.get("/my-data", headers=headers)
    assert result.status_code == 200
    assert result.json() == {
        "user_id": headers["X-User-Id"],
        "tickets": [
            {
                "id": created["id"],
                "owner_id": headers["X-User-Id"],
                **payload,
            }
        ],
        "shared_with": ["analytics"],
    }
    assert integrations.calls("analytics")
