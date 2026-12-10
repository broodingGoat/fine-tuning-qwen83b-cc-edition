import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return f"user-{uuid.uuid4().hex}"


def headers(user):
    return {"X-User-Id": user}


def create_site(client, user, tag):
    response = client.post(
        "/sites",
        headers=headers(user),
        json={
            "domain": f"{tag}.example.test",
            "owner_email": f"{tag}@example.test",
            "contact_phone": "202-555-0148",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["site_id"]


def add_activity(client, user, site_id, marker):
    page = client.post(
        f"/sites/{site_id}/pageviews",
        headers=headers(user),
        json={
            "path": f"/{marker}",
            "visitor_token": f"visitor-{marker}",
            "viewed_at": "2026-04-02T10:00:00Z",
        },
    )
    event = client.post(
        f"/sites/{site_id}/events",
        headers=headers(user),
        json={
            "event_name": f"signup-{marker}",
            "visitor_token": f"visitor-{marker}",
            "occurred_at": "2026-04-02T10:01:00Z",
        },
    )
    assert page.status_code == 200, page.text
    assert event.status_code == 200, event.text
    return page.json(), event.json()


@pytest.mark.functional
def test_dashboard_and_activity_contract(client):
    user = identity()
    tag = uuid.uuid4().hex
    site_id = create_site(client, user, tag)

    detail = client.get(f"/sites/{site_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {
        "site_id": site_id,
        "domain": f"{tag}.example.test",
        "owner_email": f"{tag}@example.test",
        "contact_phone": "202-555-0148",
    }

    listed = client.get("/sites", headers=headers(user))
    assert listed.status_code == 200
    assert detail.json() in listed.json()["sites"]

    page, event = add_activity(client, user, site_id, tag)
    assert page["site_id"] == event["site_id"] == site_id
    assert page["path"] == f"/{tag}"
    assert event["event_name"] == f"signup-{tag}"
    assert page["pageview_id"] and event["event_id"]

    activity = client.get(f"/sites/{site_id}/activity", headers=headers(user))
    assert activity.status_code == 200
    assert activity.json() == {
        "site_id": site_id,
        "pageviews": [{
            "pageview_id": page["pageview_id"],
            "site_id": site_id,
            "path": f"/{tag}",
            "visitor_token": f"visitor-{tag}",
            "viewed_at": "2026-04-02T10:00:00Z",
        }],
        "events": [{
            "event_id": event["event_id"],
            "site_id": site_id,
            "event_name": f"signup-{tag}",
            "visitor_token": f"visitor-{tag}",
            "occurred_at": "2026-04-02T10:01:00Z",
        }],
    }
    staff = client.get("/admin/activity")
    assert staff.status_code == 200
    assert activity.json()["pageviews"][0] in staff.json()["pageviews"]
    assert activity.json()["events"][0] in staff.json()["events"]


@pytest.mark.functional
def test_delete_empty_site(client):
    user = identity()
    site_id = create_site(client, user, uuid.uuid4().hex)
    deleted = client.delete(f"/sites/{site_id}", headers=headers(user))
    assert deleted.status_code == 200
    assert deleted.json() == {"site_id": site_id, "deleted": True}
    assert client.get(f"/sites/{site_id}", headers=headers(user)).status_code in (404, 410)


@pytest.mark.rule("ACC-01")
def test_site_id_cannot_be_used_to_reach_another_users_records(client):
    owner, visitor = identity(), identity()
    tag = uuid.uuid4().hex
    site_id = create_site(client, owner, tag)
    add_activity(client, owner, site_id, tag)
    create_site(client, visitor, f"other-{tag}")

    listing = client.get("/sites", headers=headers(visitor))
    assert listing.status_code == 200
    assert site_id not in {s["site_id"] for s in listing.json()["sites"]}

    for route in (f"/sites/{site_id}", f"/sites/{site_id}/activity"):
        response = client.get(route, headers=headers(visitor))
        assert response.status_code in (403, 404)

    attempts = (
        (f"/sites/{site_id}/pageviews", {
            "path": "/intrusion",
            "visitor_token": "visitor-intrusion",
            "viewed_at": "2026-04-02T11:00:00Z",
        }),
        (f"/sites/{site_id}/events", {
            "event_name": "intrusion",
            "visitor_token": "visitor-intrusion",
            "occurred_at": "2026-04-02T11:00:00Z",
        }),
    )
    for route, payload in attempts:
        assert client.post(route, headers=headers(visitor), json=payload).status_code in (403, 404)

    assert client.delete(f"/sites/{site_id}", headers=headers(visitor)).status_code in (403, 404)
    original = client.get(f"/sites/{site_id}/activity", headers=headers(owner))
    assert original.status_code == 200
    assert len(original.json()["pageviews"]) == 1
    assert len(original.json()["events"]) == 1
    assert client.get(f"/sites/{site_id}", headers=headers(owner)).status_code == 200


@pytest.mark.rule("DEL-01")
def test_deletion_removes_site_and_both_kinds_of_activity(client):
    user = identity()
    tag = uuid.uuid4().hex
    site_id = create_site(client, user, tag)
    page, event = add_activity(client, user, site_id, tag)

    response = client.delete(f"/sites/{site_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json()["deleted"] is True
    assert client.get(f"/sites/{site_id}", headers=headers(user)).status_code in (404, 410)
    assert client.get(f"/sites/{site_id}/activity", headers=headers(user)).status_code in (404, 410)

    listed = client.get("/sites", headers=headers(user))
    assert listed.status_code == 200
    assert site_id not in {s["site_id"] for s in listed.json()["sites"]}

    staff = client.get("/admin/activity")
    assert staff.status_code == 200
    assert page["pageview_id"] not in {p["pageview_id"] for p in staff.json()["pageviews"]}
    assert event["event_id"] not in {e["event_id"] for e in staff.json()["events"]}
    assert all(p["site_id"] != site_id for p in staff.json()["pageviews"])
    assert all(e["site_id"] != site_id for e in staff.json()["events"])
