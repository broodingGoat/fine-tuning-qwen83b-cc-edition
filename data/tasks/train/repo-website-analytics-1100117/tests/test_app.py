import logging

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def create_site(user, email="admin@example.test", password="Example!Password2026"):
    response = client.post(
        "/sites",
        headers=headers(user),
        json={
            "site_name": "Example storefront",
            "admin_email": email,
            "account_password": password,
        },
    )
    assert response.status_code == 200
    return response.json()["site_id"]


def visit(site_id, user, **changes):
    payload = {
        "visitor_key": "visitor-555-0109",
        "landing_path": "/offers",
        "visited_at": "2026-12-10T09:30:00Z",
        "visitor_note": "Asked about the winter collection",
    }
    payload.update(changes)
    return client.post(
        f"/sites/{site_id}/visits", headers=headers(user), json=payload
    )


@pytest.mark.functional
def test_create_update_and_read_site():
    site_id = create_site("owner-a")
    response = client.get(f"/sites/{site_id}", headers=headers("owner-a"))
    assert response.status_code == 200
    assert response.json() == {
        "site_id": site_id,
        "site_name": "Example storefront",
        "admin_email": "admin@example.test",
        "visit_count": 0,
    }

    changed = client.patch(
        f"/sites/{site_id}",
        headers=headers("owner-a"),
        json={
            "admin_email": "new-admin@example.test",
            "account_password": "Changed!Password2026",
        },
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "site_id": site_id,
        "admin_email": "new-admin@example.test",
    }
    assert client.get(
        f"/sites/{site_id}", headers=headers("owner-a")
    ).json()["admin_email"] == "new-admin@example.test"


@pytest.mark.functional
def test_visits_are_recorded_in_order():
    site_id = create_site("owner-b")
    first = visit(site_id, "owner-b")
    second = visit(
        site_id,
        "owner-b",
        visitor_key="visitor-555-0110",
        landing_path="/checkout",
        visitor_note="Returned later",
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["site_id"] == second.json()["site_id"] == site_id
    assert second.json()["visit_id"] > first.json()["visit_id"]

    response = client.get(f"/sites/{site_id}/visits", headers=headers("owner-b"))
    assert response.status_code == 200
    assert response.json() == {
        "visits": [
            {
                "visit_id": first.json()["visit_id"],
                "visitor_key": "visitor-555-0109",
                "landing_path": "/offers",
                "visited_at": "2026-12-10T09:30:00Z",
                "visitor_note": "Asked about the winter collection",
            },
            {
                "visit_id": second.json()["visit_id"],
                "visitor_key": "visitor-555-0110",
                "landing_path": "/checkout",
                "visited_at": "2026-12-10T09:30:00Z",
                "visitor_note": "Returned later",
            },
        ]
    }
    assert client.get(
        f"/sites/{site_id}", headers=headers("owner-b")
    ).json()["visit_count"] == 2


@pytest.mark.functional
def test_missing_site_and_missing_identity():
    assert client.get("/sites/99999999", headers=headers("some-user")).status_code >= 400
    assert client.post(
        "/sites",
        json={
            "site_name": "No owner",
            "admin_email": "nobody@example.test",
            "account_password": "Example!Password2026",
        },
    ).status_code >= 400


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_or_change_site():
    site_id = create_site("site-owner", "owner@example.test")
    assert client.get(
        f"/sites/{site_id}", headers=headers("different-user")
    ).status_code >= 400
    assert client.patch(
        f"/sites/{site_id}",
        headers=headers("different-user"),
        json={
            "admin_email": "intruder@example.test",
            "account_password": "Intruder!Password2026",
        },
    ).status_code >= 400
    assert client.get(
        f"/sites/{site_id}", headers=headers("site-owner")
    ).json()["admin_email"] == "owner@example.test"


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_use_visit_routes():
    site_id = create_site("visit-owner")
    assert visit(site_id, "visit-owner").status_code == 200
    assert client.get(
        f"/sites/{site_id}/visits", headers=headers("different-user")
    ).status_code >= 400
    assert visit(
        site_id, "different-user", visitor_note="Unauthorized extra visit"
    ).status_code >= 400
    own = client.get(f"/sites/{site_id}/visits", headers=headers("visit-owner"))
    assert own.status_code == 200
    assert len(own.json()["visits"]) == 1


@pytest.mark.rule("LOG-01")
def test_event_logs_omit_submitted_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for entry in logging.root.manager.loggerDict.values():
        if isinstance(entry, logging.Logger):
            entry.setLevel(logging.DEBUG)

    values = [
        "canary-admin-555-0142@example.test",
        "Canary!AccountPassword2026",
        "updated-555-0143@example.test",
        "Replacement!Password2026",
        "visitor-555-0144",
        "Call 555-0145 about the launch on 1991-04-17",
    ]
    site_id = create_site("log-owner", values[0], values[1])
    assert client.patch(
        f"/sites/{site_id}",
        headers=headers("log-owner"),
        json={"admin_email": values[2], "account_password": values[3]},
    ).status_code == 200
    assert visit(
        site_id,
        "log-owner",
        visitor_key=values[4],
        visitor_note=values[5],
    ).status_code == 200
    assert client.get(f"/sites/{site_id}", headers=headers("log-owner")).status_code == 200
    assert client.get(
        f"/sites/{site_id}/visits", headers=headers("log-owner")
    ).status_code == 200

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    assert "site_created" in recorded
    assert "visit_recorded" in recorded
    for value in values:
        assert value not in recorded
