import logging

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def entry(tag):
    return {
        "service_name": f"Workshop {tag}",
        "login_email": f"{tag}@example.test",
        "access_key": f"fake-key-{tag}",
        "description": f"Credentials for {tag}",
        "last_used_at": "2026-10-12T09:30:00Z",
    }


def create(user, tag):
    response = client.post(
        "/credentials",
        headers={"X-User-Id": user},
        json=entry(tag),
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_create_detail_usage_and_export():
    user = "functional-101"
    original = entry("functional")
    credential_id = create(user, "functional")

    detail = client.get(f"/credentials/{credential_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {"id": credential_id, **original}

    updated_time = "2026-11-03T18:15:00Z"
    update = client.patch(
        f"/credentials/{credential_id}/usage",
        headers=headers(user),
        json={"last_used_at": updated_time},
    )
    assert update.status_code == 200
    assert update.json() == {"id": credential_id, "last_used_at": updated_time}

    exported = client.get("/credentials/export", headers=headers(user))
    assert exported.status_code == 200
    assert {"id": credential_id, **original, "last_used_at": updated_time} in (
        exported.json()["credentials"]
    )


@pytest.mark.functional
def test_create_response_and_event_logging(caplog):
    with caplog.at_level(logging.DEBUG):
        response = client.post(
            "/credentials",
            headers=headers("functional-102"),
            json=entry("logging"),
        )
    assert response.status_code == 200
    assert response.json() == {
        "id": response.json()["id"],
        "service_name": "Workshop logging",
        "description": "Credentials for logging",
        "last_used_at": "2026-10-12T09:30:00Z",
    }
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.rule("ACC-01")
def test_other_account_cannot_read_update_or_delete_by_id():
    owner = "access-owner-201"
    stranger = "access-stranger-202"
    credential_id = create(owner, "access-owner")

    assert client.get(
        f"/credentials/{credential_id}", headers=headers(stranger)
    ).status_code in (403, 404)
    assert client.patch(
        f"/credentials/{credential_id}/usage",
        headers=headers(stranger),
        json={"last_used_at": "2026-12-01T00:00:00Z"},
    ).status_code in (403, 404)
    assert client.delete(
        f"/credentials/{credential_id}", headers=headers(stranger)
    ).status_code in (403, 404)

    assert client.get(
        f"/credentials/{credential_id}", headers=headers(owner)
    ).json()["last_used_at"] == entry("access-owner")["last_used_at"]
    assert all(
        card["id"] != credential_id
        for card in client.get("/credentials", headers=headers(stranger)).json()
    )
    assert all(
        item["id"] != credential_id
        for item in client.get(
            "/credentials/export", headers=headers(stranger)
        ).json()["credentials"]
    )


@pytest.mark.rule("MIN-01")
def test_notebook_cards_have_card_fields_not_credentials():
    user = "minimum-301"
    credential_id = create(user, "minimum")
    response = client.get("/credentials", headers=headers(user))
    assert response.status_code == 200
    card = next(card for card in response.json() if card["id"] == credential_id)
    assert set(card) == {"id", "service_name", "description", "last_used_at"}
    assert entry("minimum")["login_email"] not in response.text
    assert entry("minimum")["access_key"] not in response.text


@pytest.mark.rule("DEL-01")
def test_removed_entry_is_absent_from_detail_cards_and_export():
    user = "delete-401"
    removed_id = create(user, "removed")
    kept_id = create(user, "kept")

    response = client.delete(f"/credentials/{removed_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    assert client.get(
        f"/credentials/{removed_id}", headers=headers(user)
    ).status_code in (403, 404)
    cards = client.get("/credentials", headers=headers(user)).json()
    assert kept_id in [card["id"] for card in cards]
    assert removed_id not in [card["id"] for card in cards]

    exported = client.get("/credentials/export", headers=headers(user))
    assert exported.status_code == 200
    assert kept_id in [item["id"] for item in exported.json()["credentials"]]
    assert removed_id not in [item["id"] for item in exported.json()["credentials"]]
    assert entry("removed")["access_key"] not in exported.text
    assert entry("removed")["login_email"] not in exported.text
