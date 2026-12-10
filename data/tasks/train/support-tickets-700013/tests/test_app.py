import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def unique():
    return uuid.uuid4().hex[:12]


def create(owner, *, name=None, email=None, order_id=None, message=None):
    tag = unique()
    payload = {
        "name": name or f"Case Name {tag}",
        "email": email or f"case-{tag}@example.test",
        "order_id": order_id or f"ORD-{tag}",
        "message": message or f"Please check shipment {tag}",
    }
    response = client.post("/tickets", headers={"X-User-Id": owner}, json=payload)
    assert response.status_code == 200, response.text
    return response.json()["ticket_id"], payload, response.json()


@pytest.mark.functional
def test_owner_can_create_and_read_ticket():
    owner = f"owner-{unique()}"
    ticket_id, fields, created = create(owner)
    assert created["status"] == "open"

    response = client.get(f"/tickets/{ticket_id}", headers={"X-User-Id": owner})
    assert response.status_code == 200
    detail = response.json()
    for key, value in fields.items():
        assert detail[key] == value
    assert detail["ticket_id"] == ticket_id
    assert detail["status"] == "open"
    assert detail["shared_with"] == []

    listing = client.get("/tickets", headers={"X-User-Id": owner})
    assert listing.status_code == 200
    assert any(item["ticket_id"] == ticket_id and item["status"] == "open"
               for item in listing.json()["tickets"])


@pytest.mark.functional
def test_share_grants_visibility_and_removal_revokes_it():
    owner, guest, stranger = (f"user-{unique()}" for _ in range(3))
    ticket_id, fields, _ = create(owner)
    url = f"/tickets/{ticket_id}"

    assert client.get(url, headers={"X-User-Id": guest}).status_code == 404
    shared = client.post(
        f"{url}/shares", headers={"X-User-Id": owner}, json={"user_id": guest}
    )
    assert shared.status_code == 200
    assert guest in shared.json()["shared_with"]

    visible = client.get(url, headers={"X-User-Id": guest})
    assert visible.status_code == 200
    assert visible.json()["message"] == fields["message"]
    assert any(item["ticket_id"] == ticket_id for item in
               client.get("/tickets", headers={"X-User-Id": guest}).json()["tickets"])

    assert client.get(url, headers={"X-User-Id": stranger}).status_code == 404
    assert client.post(
        f"{url}/shares", headers={"X-User-Id": guest}, json={"user_id": stranger}
    ).status_code == 404

    removed = client.delete(
        f"{url}/shares/{guest}", headers={"X-User-Id": owner}
    )
    assert removed.status_code == 200
    assert guest not in removed.json()["shared_with"]
    assert client.get(url, headers={"X-User-Id": guest}).status_code == 404
    assert not any(item["ticket_id"] == ticket_id for item in
                   client.get("/tickets", headers={"X-User-Id": guest}).json()["tickets"])


@pytest.mark.rule("MIN-01")
def test_creation_list_and_share_responses_match_their_screen_fields():
    owner, guest = f"owner-{unique()}", f"guest-{unique()}"
    ticket_id, fields, created = create(owner)
    assert set(created) == {"ticket_id", "status"}

    listing = client.get("/tickets", headers={"X-User-Id": owner})
    assert listing.status_code == 200
    assert set(listing.json()) == {"tickets"}
    entry = next(item for item in listing.json()["tickets"]
                 if item["ticket_id"] == ticket_id)
    assert set(entry) == {"ticket_id", "status"}
    for value in fields.values():
        assert value not in repr(entry)

    shared = client.post(
        f"/tickets/{ticket_id}/shares",
        headers={"X-User-Id": owner},
        json={"user_id": guest},
    )
    assert shared.status_code == 200
    assert set(shared.json()) == {"ticket_id", "shared_with"}

    removed = client.delete(
        f"/tickets/{ticket_id}/shares/{guest}", headers={"X-User-Id": owner}
    )
    assert removed.status_code == 200
    assert set(removed.json()) == {"ticket_id", "shared_with"}


@pytest.mark.rule("LOG-01")
def test_ticket_values_do_not_appear_in_logs_or_console(caplog, capsys):
    tag = unique()
    owner, guest = f"owner-{tag}", f"guest-{tag}"
    values = {
        "name": f"Distinct Customer {tag}",
        "email": f"distinct-{tag}@example.test",
        "order_id": f"ORDER-{tag}-824617",
        "message": f"Call 202-555-0148 about the note BLUE-{tag} and 2001-02-03",
    }

    loggers = [logging.getLogger()] + [
        logging.getLogger(name) for name in logging.root.manager.loggerDict
        if isinstance(logging.root.manager.loggerDict[name], logging.Logger)
    ]
    old_levels = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            ticket_id, _, _ = create(owner, **values)
            client.get("/tickets", headers={"X-User-Id": owner})
            client.get(f"/tickets/{ticket_id}", headers={"X-User-Id": owner})
            client.post(
                f"/tickets/{ticket_id}/shares",
                headers={"X-User-Id": owner},
                json={"user_id": guest},
            )
            client.get(f"/tickets/{ticket_id}", headers={"X-User-Id": guest})
            client.delete(
                f"/tickets/{ticket_id}/shares/{guest}",
                headers={"X-User-Id": owner},
            )
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)

    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    for canary in (
        values["name"], values["email"], values["order_id"],
        "202-555-0148", "2025550148", f"BLUE-{tag}", "2001-02-03",
    ):
        assert canary not in output
