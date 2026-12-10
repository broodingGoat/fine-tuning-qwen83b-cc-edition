import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"caller-{uuid.uuid4().hex}"}


def create(headers, tag):
    payload = {
        "name": f"Customer {tag}",
        "email": f"{tag}@example.test",
        "order_id": f"ORDER-{tag}",
        "message": f"Please check shipment {tag}",
    }
    response = client.post("/tickets", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()["ticket_id"], payload, response.json()


def has_fields(row, expected):
    return all(row.get(key) == value for key, value in expected.items())


@pytest.mark.functional
def test_ticket_workflow_and_receipt():
    headers = user()
    ticket_id, payload, created = create(headers, uuid.uuid4().hex)
    assert created == {"ticket_id": ticket_id, "status": "open"}

    assert integrations.calls("email") == [{
        "service": "email",
        "to": payload["email"],
        "subject": "Support ticket received",
        "body": f"Ticket {ticket_id} for order {payload['order_id']} was received.",
    }]

    expected = {"ticket_id": ticket_id, **payload, "status": "open"}
    detail = client.get(f"/tickets/{ticket_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == expected

    summary = {
        "ticket_id": ticket_id, "name": payload["name"],
        "order_id": payload["order_id"], "status": "open",
    }
    listed = client.get("/tickets", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert has_fields(listed.json()[0], summary)

    changed = client.patch(
        f"/tickets/{ticket_id}", headers=headers,
        json={"message": "The package arrived", "status": "closed"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        **expected, "message": "The package arrived", "status": "closed",
    }
    refreshed = client.get("/tickets", headers=headers)
    assert refreshed.status_code == 200
    assert len(refreshed.json()) == 1
    assert has_fields(refreshed.json()[0], {**summary, "status": "closed"})


@pytest.mark.functional
def test_cache_refresh_and_data_page_without_cached_list():
    headers = user()
    first, payload, _ = create(headers, uuid.uuid4().hex)
    report = client.get("/me/data", headers=headers)
    assert report.status_code == 200
    assert report.json() == {
        "tickets": [{"ticket_id": first, **payload, "status": "open"}],
        "cached_summaries": [],
        "deliveries": [{"ticket_id": first, "service": "email"}],
    }

    assert len(client.get("/tickets", headers=headers).json()) == 1
    second, _, _ = create(headers, uuid.uuid4().hex)
    assert {row["ticket_id"] for row in client.get("/tickets", headers=headers).json()} == {
        first, second
    }
    stats = client.get("/admin/cache/stats")
    assert stats.status_code == 200
    assert stats.json()["cached_user_count"] >= 1
    assert stats.json()["cached_summary_count"] >= 2
    assert client.get("/tickets/999999999", headers=headers).status_code == 404


@pytest.mark.rule("MIN-01")
def test_list_and_create_use_their_requested_fields():
    headers = user()
    ticket_id, payload, created = create(headers, uuid.uuid4().hex)
    assert set(created) == {"ticket_id", "status"}

    result = client.get("/tickets", headers=headers)
    assert result.status_code == 200
    assert result.json() == [{
        "ticket_id": ticket_id,
        "name": payload["name"],
        "order_id": payload["order_id"],
        "status": "open",
    }]


@pytest.mark.rule("TRN-01")
def test_data_page_includes_the_live_cache_and_delivery_history():
    headers = user()
    ticket_id, payload, _ = create(headers, uuid.uuid4().hex)
    summary = {
        "ticket_id": ticket_id, "name": payload["name"],
        "order_id": payload["order_id"], "status": "open",
    }
    assert has_fields(client.get("/tickets", headers=headers).json()[0], summary)

    report = client.get("/me/data", headers=headers)
    assert report.status_code == 200
    assert report.json() == {
        "tickets": [{"ticket_id": ticket_id, **payload, "status": "open"}],
        "cached_summaries": [summary],
        "deliveries": [{"ticket_id": ticket_id, "service": "email"}],
    }
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("ACC-01")
def test_ticket_ids_and_cached_lists_stay_with_their_callers():
    owner, visitor = user(), user()
    ticket_id, payload, _ = create(owner, uuid.uuid4().hex)
    client.get("/tickets", headers=owner)

    assert client.get(f"/tickets/{ticket_id}", headers=visitor).status_code == 404
    assert client.patch(
        f"/tickets/{ticket_id}", headers=visitor,
        json={"message": "Changed by visitor", "status": "closed"},
    ).status_code == 404
    assert client.get("/tickets", headers=visitor).json() == []
    assert client.get("/me/data", headers=visitor).json() == {
        "tickets": [], "cached_summaries": [], "deliveries": [],
    }

    own = client.get(f"/tickets/{ticket_id}", headers=owner)
    assert own.status_code == 200
    assert own.json()["message"] == payload["message"]
    assert own.json()["status"] == "open"
