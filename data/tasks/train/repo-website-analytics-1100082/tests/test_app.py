import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    with TestClient(app) as test_client:
        yield test_client


def account():
    return {"X-User-Id": f"site-{uuid.uuid4().hex}"}


def visit_data(label):
    return {
        "visitor_key": f"browser-{label}-5550123",
        "page_path": f"/product/{label}",
        "visited_at": "2026-08-12T14:30:00Z",
        "referrer": f"https://ref.example.test/{label}",
        "campaign_tag": f"campaign-{label}",
    }


def add_visit(client, headers, data):
    response = client.post("/visits", headers=headers, json=data)
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_visit_timeline_and_staff_totals(client):
    first, second = account(), account()
    label = uuid.uuid4().hex
    data = visit_data(label)

    created = add_visit(client, first, data)
    assert isinstance(created["visit_id"], int)
    assert created["page_path"] == data["page_path"]
    assert created["visited_at"] == data["visited_at"]

    own = client.get("/visits", headers=first)
    other = client.get("/visits", headers=second)
    assert own.status_code == other.status_code == 200
    assert any(v["visit_id"] == created["visit_id"] for v in own.json()["visits"])
    assert not any(v["visit_id"] == created["visit_id"] for v in other.json()["visits"])

    overview = client.get("/admin/overview")
    assert overview.status_code == 200
    assert overview.json()["total_visits"] >= 1
    assert {"page_path": data["page_path"], "views": 1} in overview.json()["page_counts"]


@pytest.mark.functional
def test_preferences_and_required_account_header(client):
    headers = account()
    initial = client.get("/preferences", headers=headers)
    assert initial.status_code == 200
    assert initial.json() == {"analytics_enabled": False}

    changed = client.post(
        "/preferences", headers=headers, json={"analytics_enabled": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"analytics_enabled": True}
    assert client.get("/preferences", headers=headers).json() == {
        "analytics_enabled": True
    }

    assert client.get("/visits").status_code in (401, 403, 422)


@pytest.mark.rule("CON-01")
def test_forwarding_requires_current_account_preference(client):
    headers, other = account(), account()
    label = uuid.uuid4().hex

    add_visit(client, headers, visit_data(label + "-before"))
    assert integrations.calls("analytics") == []

    enabled = client.post(
        "/preferences", headers=headers, json={"analytics_enabled": True}
    )
    assert enabled.status_code == 200
    during = visit_data(label + "-during")
    add_visit(client, headers, during)

    tracked = integrations.calls("analytics")
    assert len(tracked) == 1
    assert tracked[0]["event"] == "page_view"
    assert tracked[0]["properties"] == {
        "visitor_key": during["visitor_key"],
        "page_path": during["page_path"],
        "visited_at": during["visited_at"],
    }

    add_visit(client, other, visit_data(label + "-other"))
    assert len(integrations.calls("analytics")) == 1

    withdrawn = client.post(
        "/preferences", headers=headers, json={"analytics_enabled": False}
    )
    assert withdrawn.status_code == 200
    assert client.get("/preferences", headers=headers).json() == {
        "analytics_enabled": False
    }
    add_visit(client, headers, visit_data(label + "-after"))
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("MIN-01")
def test_timeline_and_creation_reply_are_timeline_projections(client):
    headers = account()
    first = visit_data(uuid.uuid4().hex)
    second = visit_data(uuid.uuid4().hex)

    created_first = add_visit(client, headers, first)
    created_second = add_visit(client, headers, second)
    expected = [
        {
            "visit_id": created_first["visit_id"],
            "page_path": first["page_path"],
            "visited_at": first["visited_at"],
        },
        {
            "visit_id": created_second["visit_id"],
            "page_path": second["page_path"],
            "visited_at": second["visited_at"],
        },
    ]

    assert created_first == expected[0]
    assert created_second == expected[1]
    response = client.get("/visits", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"visits": expected}

    returned = repr(response.json())
    for data in (first, second):
        for field in ("visitor_key", "referrer", "campaign_tag"):
            assert data[field] not in returned


@pytest.mark.rule("MIN-01")
def test_staff_overview_contains_counts_not_visit_rows(client):
    headers = account()
    data = visit_data(uuid.uuid4().hex)
    add_visit(client, headers, data)

    response = client.get("/admin/overview")
    assert response.status_code == 200
    overview = response.json()
    assert set(overview) == {"total_visits", "page_counts"}
    assert all(set(row) == {"page_path", "views"} for row in overview["page_counts"])
    for field in ("visitor_key", "referrer", "campaign_tag"):
        assert data[field] not in repr(overview)
