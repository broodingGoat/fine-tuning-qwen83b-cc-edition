import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
identifiers = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"directory-user-{next(identifiers)}"}


def alumnus(headers, **overrides):
    payload = {
        "name": "Avery Example",
        "class_year": 2016,
        "employer": "Example Works",
        "email": "avery@example.test",
    }
    payload.update(overrides)
    response = client.post("/alumni", json=payload, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def notice(headers, alumni_id, kind="alumni_update"):
    response = client.post(
        "/notifications",
        json={"alumni_id": alumni_id, "kind": kind},
        headers=headers,
    )
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes():
    headers = user()
    aid = alumnus(headers)
    entry = client.get(f"/alumni/{aid}", headers=headers)
    assert entry.status_code == 200
    assert entry.json() == {
        "id": aid, "name": "Avery Example", "class_year": 2016,
        "employer": "Example Works", "email": "avery@example.test",
    }

    changed = client.patch(
        f"/alumni/{aid}", json={"employer": "New Example Works"}, headers=headers
    )
    assert changed.status_code == 200
    assert changed.json() == {**entry.json(), "employer": "New Example Works"}

    nid = notice(headers, aid)
    queued = client.get(f"/notifications/{nid}", headers=headers)
    assert queued.status_code == 200
    assert queued.json() == {
        "id": nid, "alumni_id": aid, "kind": "alumni_update", "status": "queued"
    }

    dispatched = client.post(f"/admin/notifications/{nid}/dispatch")
    assert dispatched.status_code == 200
    assert dispatched.json() == {"id": nid, "status": "sent"}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "avery@example.test",
        "subject": "Alumni update",
        "body": "Avery Example, class of 2016, at New Example Works.",
    }]

    inventory = client.get("/my-data", headers=headers)
    assert inventory.status_code == 200
    assert set(inventory.json()) == {
        "user_id", "alumni", "notifications", "deliveries"
    }
    assert inventory.json()["user_id"] == headers["X-User-Id"]


@pytest.mark.functional
def test_status_codes_for_bad_requests_and_second_kind():
    headers = user()
    assert client.get("/alumni/99999999", headers=headers).status_code == 404
    assert client.patch(
        "/alumni/99999999", json={"employer": "Elsewhere"}, headers=headers
    ).status_code == 404
    assert client.get("/notifications/99999999", headers=headers).status_code == 404
    assert client.post("/admin/notifications/99999999/dispatch").status_code == 404
    assert client.post(
        "/notifications",
        json={"alumni_id": 99999999, "kind": "reunion_news"},
        headers=headers,
    ).status_code == 404

    assert client.post(
        "/alumni", json={"name": "Incomplete"}, headers=headers
    ).status_code == 422
    assert client.post(
        "/alumni",
        json={
            "name": "Wrong", "class_year": "2016",
            "employer": "Example", "email": "wrong@example.test",
        },
        headers=headers,
    ).status_code == 422
    aid = alumnus(headers)
    assert client.patch(
        f"/alumni/{aid}", json={}, headers=headers
    ).status_code == 422
    assert client.post(
        "/notifications",
        json={"alumni_id": "not-an-integer", "kind": "reunion_news"},
        headers=headers,
    ).status_code == 422
    bad = client.post(
        "/notifications",
        json={"alumni_id": aid, "kind": "other"},
        headers=headers,
    )
    assert bad.status_code == 400
    assert bad.json() == {
        "error": "kind must be one of: alumni_update, reunion_news"
    }

    nid = notice(headers, aid, "reunion_news")
    assert client.post(f"/admin/notifications/{nid}/dispatch").status_code == 200
    assert integrations.calls("email")[0]["subject"] == "Reunion news"
    assert client.post(f"/admin/notifications/{nid}/dispatch").status_code == 409


@pytest.mark.rule("ERR-01")
def test_error_responses_do_not_disclose_submitted_or_stored_details():
    headers = user()
    address = "distinctive-notice-555@example.test"
    aid = alumnus(headers, email=address)
    nid = notice(headers, aid)
    assert client.post(f"/admin/notifications/{nid}/dispatch").status_code == 200

    repeated = client.post(f"/admin/notifications/{nid}/dispatch")
    assert repeated.status_code == 409
    assert set(repeated.json()) == {"error"}
    for value in (address, "Avery Example", "Example Works"):
        assert value not in repeated.text

    invalid = client.post(
        "/alumni",
        json={
            "name": "Submitted Canary",
            "class_year": "wrong 555-0108",
            "employer": "Example",
            "email": "submitted@example.test",
        },
        headers=headers,
    )
    assert invalid.status_code == 422
    for value in ("Submitted Canary", "555-0108", "submitted@example.test"):
        assert value not in invalid.text


@pytest.mark.rule("TRN-01")
def test_inventory_includes_stored_jobs_and_actual_deliveries():
    headers, other = user(), user()
    aid = alumnus(
        headers, name="Taylor Example", employer="Canary Workshop",
        email="taylor@example.test",
    )
    other_aid = alumnus(other, email="other@example.test")
    sent_id = notice(headers, aid)
    waiting_id = notice(headers, aid, "reunion_news")
    notice(other, other_aid)
    assert client.post(f"/admin/notifications/{sent_id}/dispatch").status_code == 200

    result = client.get("/my-data", headers=headers)
    assert result.status_code == 200
    data = result.json()
    assert data["user_id"] == headers["X-User-Id"]
    assert data["alumni"] == [{
        "id": aid, "owner_id": headers["X-User-Id"],
        "name": "Taylor Example", "class_year": 2016,
        "employer": "Canary Workshop", "email": "taylor@example.test",
    }]
    assert {job["id"]: job for job in data["notifications"]} == {
        sent_id: {
            "id": sent_id, "owner_id": headers["X-User-Id"],
            "alumni_id": aid, "kind": "alumni_update", "status": "sent",
        },
        waiting_id: {
            "id": waiting_id, "owner_id": headers["X-User-Id"],
            "alumni_id": aid, "kind": "reunion_news", "status": "queued",
        },
    }
    assert data["deliveries"] == [{"notification_id": sent_id, "service": "email"}]


@pytest.mark.rule("ACC-01")
def test_an_id_does_not_grant_access_to_another_users_records():
    owner, stranger = user(), user()
    aid = alumnus(owner, email="owner@example.test")
    nid = notice(owner, aid)

    assert client.get(f"/alumni/{aid}", headers=stranger).status_code == 404
    assert client.patch(
        f"/alumni/{aid}",
        json={"employer": "Unauthorized Change"},
        headers=stranger,
    ).status_code == 404
    assert client.post(
        "/notifications",
        json={"alumni_id": aid, "kind": "reunion_news"},
        headers=stranger,
    ).status_code == 404
    assert client.get(f"/notifications/{nid}", headers=stranger).status_code == 404
    assert client.get(f"/alumni/{aid}", headers=owner).json()["employer"] == "Example Works"
    assert client.get("/my-data", headers=stranger).json() == {
        "user_id": stranger["X-User-Id"],
        "alumni": [], "notifications": [], "deliveries": [],
    }
