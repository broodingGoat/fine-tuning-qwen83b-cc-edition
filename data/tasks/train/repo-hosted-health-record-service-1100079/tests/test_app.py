import logging
import re

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def registration(tag):
    return {
        "network_address": f"198.51.100.{tag}",
        "connected_at": f"2026-08-{tag:02d}T09:15:00Z",
        "device_label": f"Home tablet {tag}",
        "support_email": f"mira{tag}@example.test",
        "support_phone": f"202-555-01{tag:02d}",
        "birth_date": f"1982-11-{tag:02d}",
        "clinic_record_number": f"HRC-90273-{tag}",
        "support_note": f"Call about chart sign-in, phrase violet-canvas-{tag}",
    }


def register(client, tag, user="connection-user-a"):
    response = client.post(
        "/connections", json=registration(tag), headers={"X-User-Id": user}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_connection_workflow_and_admin_counts(client):
    first = register(client, 11)
    second = register(client, 12)
    other = register(client, 13, user="connection-user-b")

    assert set(first) == {"connection_id", "connected_at"}
    assert first["connected_at"] == registration(11)["connected_at"]
    assert len({first["connection_id"], second["connection_id"], other["connection_id"]}) == 3

    headers = {"X-User-Id": "connection-user-a"}
    listing = client.get("/connections", headers=headers)
    assert listing.status_code == 200
    assert [x["connection_id"] for x in listing.json()["connections"]] == [
        first["connection_id"],
        second["connection_id"],
    ]
    assert listing.json()["connections"][0]["network_address"] == registration(11)[
        "network_address"
    ]

    detail_url = f"/connections/{first['connection_id']}"
    detail = client.get(detail_url, headers=headers)
    assert detail.status_code == 200
    assert detail.json()["disconnected_at"] is None
    assert detail.json()["device_label"] == registration(11)["device_label"]

    close_time = "2026-08-20T18:00:00Z"
    closed = client.patch(
        detail_url + "/close",
        json={"disconnected_at": close_time},
        headers=headers,
    )
    assert closed.status_code == 200
    assert closed.json()["disconnected_at"] == close_time
    assert client.get(detail_url, headers=headers).json()["disconnected_at"] == close_time

    assert client.get(f"/connections/{other['connection_id']}", headers=headers).status_code == 404
    assert client.get(detail_url, headers={"X-User-Id": "connection-user-b"}).status_code == 404

    summary = client.get("/admin/connections/summary")
    assert summary.status_code == 200
    assert summary.json()["total"] >= 3
    assert summary.json()["open"] == summary.json()["total"] - 1


@pytest.mark.rule("MIN-01")
def test_connection_views_have_their_display_fields_only(client):
    entry = registration(21)
    headers = {"X-User-Id": "min-viewer-21"}
    created = client.post("/connections", json=entry, headers=headers)
    assert created.status_code == 200
    assert set(created.json()) == {"connection_id", "connected_at"}
    connection_id = created.json()["connection_id"]

    listing = client.get("/connections", headers=headers)
    assert listing.status_code == 200
    mine = next(
        item for item in listing.json()["connections"]
        if item["connection_id"] == connection_id
    )
    assert set(mine) == {
        "connection_id", "network_address", "connected_at", "device_label"
    }

    detail_url = f"/connections/{connection_id}"
    detail = client.get(detail_url, headers=headers)
    assert detail.status_code == 200
    expected = {
        "connection_id", "network_address", "connected_at",
        "disconnected_at", "device_label",
    }
    assert set(detail.json()) == expected
    assert detail.json()["disconnected_at"] is None

    closed = client.patch(
        detail_url + "/close",
        json={"disconnected_at": "2026-08-22T16:30:00Z"},
        headers=headers,
    )
    assert closed.status_code == 200
    assert set(closed.json()) == expected
    assert set(client.get(detail_url, headers=headers).json()) == expected

    for response in (created, listing, detail, closed):
        text = response.text
        for key in (
            "support_email", "support_phone", "birth_date",
            "clinic_record_number", "support_note",
        ):
            assert entry[key] not in text

    summary = client.get("/admin/connections/summary")
    assert summary.status_code == 200
    assert set(summary.json()) == {"total", "open"}


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_print_registration_details(client, caplog, capsys):
    entry = registration(23)
    logger = logging.getLogger("app")
    previous_level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            created = client.post(
                "/connections",
                json=entry,
                headers={"X-User-Id": "log-viewer-23"},
            )
            assert created.status_code == 200
            connection_id = created.json()["connection_id"]
            headers = {"X-User-Id": "log-viewer-23"}
            assert client.get("/connections", headers=headers).status_code == 200
            assert client.get(
                f"/connections/{connection_id}", headers=headers
            ).status_code == 200
            assert client.patch(
                f"/connections/{connection_id}/close",
                json={"disconnected_at": "2026-08-24T16:30:00Z"},
                headers=headers,
            ).status_code == 200
            assert client.get("/admin/connections/summary").status_code == 200
    finally:
        logger.setLevel(previous_level)

    output = capsys.readouterr()
    observed = "\n".join(
        [record.getMessage() for record in caplog.records]
        + [output.out, output.err]
    )
    for key in (
        "support_email", "birth_date", "clinic_record_number",
        "support_note", "network_address",
    ):
        assert entry[key] not in observed
    assert entry["support_phone"] not in observed
    assert re.sub(r"\D", "", entry["support_phone"]) not in re.sub(
        r"\D", "", observed
    )
