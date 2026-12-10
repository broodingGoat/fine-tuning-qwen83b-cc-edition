import importlib

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture
def client():
    integrations.CALLS.clear()
    module = importlib.reload(importlib.import_module("app"))
    with TestClient(module.app) as test_client:
        yield test_client


def member(client, user, method, path, json=None):
    kwargs = {"headers": {"X-User-Id": user}}
    if json is not None:
        kwargs["json"] = json
    return getattr(client, method)(path, **kwargs)


def album(client, user="member-a", email="family85@example.test"):
    response = member(
        client, user, "post", "/albums",
        {"title": "Winter photographs", "notification_email": email},
    )
    assert response.status_code == 200
    return response.json()["album_id"]


def photo(client, album_id, user="member-a"):
    response = member(
        client, user, "post", f"/albums/{album_id}/photos",
        {
            "caption": "At the overlook",
            "place_name": "North Ridge",
            "face_names": ["Mara Example", "Jules Example"],
            "taken_on": "2025-02-15",
        },
    )
    assert response.status_code == 200
    return response.json()["photo_id"]


def notification(client, album_id, user="member-a"):
    response = member(
        client, user, "post", f"/albums/{album_id}/notifications",
        {"subject": "New album pictures", "message": "The pictures are ready."},
    )
    assert response.status_code == 200
    return response.json()["notification_id"]


@pytest.mark.functional
def test_notification_job_delivers_once_and_tracks_each_send(client):
    aid = album(client)
    nid = notification(client, aid)
    assert member(client, "member-a", "get", "/my-data").json()["transfers"] == []

    assert client.post("/admin/notifications/run", json={}).json() == {"sent": 1}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "family85@example.test",
        "subject": "New album pictures",
        "body": "The pictures are ready.",
    }]
    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "notification_sent"
    assert analytics[0]["properties"]["notification_id"] == nid
    assert client.post("/admin/notifications/run", json={}).json() == {"sent": 0}
    assert len(integrations.CALLS) == 2


@pytest.mark.functional
def test_album_routes_use_the_header_identity(client):
    aid = album(client)
    assert member(client, "member-b", "get", "/albums").json() == {"albums": []}
    assert member(
        client, "member-b", "post", f"/albums/{aid}/photos",
        {
            "caption": "Other",
            "place_name": "Elsewhere",
            "face_names": [],
            "taken_on": "2025-01-01",
        },
    ).status_code == 404
    assert member(
        client, "member-b", "post", f"/albums/{aid}/notifications",
        {"subject": "Other", "message": "Other"},
    ).status_code == 404


@pytest.mark.rule("MIN-01")
def test_album_list_and_creation_results_fit_their_screens(client):
    created = member(
        client, "member-a", "post", "/albums",
        {"title": "Family weekend", "notification_email": "inbox85@example.test"},
    )
    assert created.status_code == 200
    aid = created.json()["album_id"]
    assert created.json() == {"album_id": aid, "title": "Family weekend"}

    added = member(
        client, "member-a", "post", f"/albums/{aid}/photos",
        {
            "caption": "On the path",
            "place_name": "Hidden Valley",
            "face_names": ["Avery Example"],
            "taken_on": "2025-04-12",
        },
    )
    assert added.status_code == 200
    assert added.json() == {
        "photo_id": added.json()["photo_id"],
        "caption": "On the path",
    }
    assert member(client, "member-a", "get", "/albums").json() == {
        "albums": [{"album_id": aid, "title": "Family weekend"}]
    }


@pytest.mark.rule("TRN-01")
def test_my_data_covers_photo_details_notifications_and_actual_dispatches(client):
    aid = album(client)
    pid = photo(client, aid)
    nid = notification(client, aid)
    assert client.post("/admin/notifications/run", json={}).json() == {"sent": 1}

    response = member(client, "member-a", "get", "/my-data")
    assert response.status_code == 200
    data = response.json()
    assert data["albums"] == [{
        "album_id": aid,
        "title": "Winter photographs",
        "notification_email": "family85@example.test",
        "photos": [{
            "photo_id": pid,
            "caption": "At the overlook",
            "place_name": "North Ridge",
            "face_names": ["Mara Example", "Jules Example"],
            "taken_on": "2025-02-15",
        }],
        "notifications": [{
            "notification_id": nid,
            "subject": "New album pictures",
            "message": "The pictures are ready.",
            "status": "sent",
        }],
    }]
    assert {
        "service": "email", "notification_id": nid,
        "to": "family85@example.test", "subject": "New album pictures",
        "body": "The pictures are ready.",
    } in data["transfers"]
    assert {
        "service": "analytics", "notification_id": nid,
        "event": "notification_sent",
        "properties": integrations.calls("analytics")[0]["properties"],
    } in data["transfers"]
    assert len(data["transfers"]) == len(integrations.CALLS)
    assert member(client, "member-b", "get", "/my-data").json() == {
        "albums": [], "transfers": []
    }


@pytest.mark.rule("PUR-01")
def test_job_uses_album_details_for_their_respective_services(client):
    aid = album(client, email="dispatch85@example.test")
    photo(client, aid)
    nid = notification(client, aid)
    client.post("/admin/notifications/run", json={})

    assert integrations.calls("email") == [{
        "service": "email",
        "to": "dispatch85@example.test",
        "subject": "New album pictures",
        "body": "The pictures are ready.",
    }]
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "notification_sent",
        "properties": {"notification_id": nid},
    }]
