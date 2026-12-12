import logging

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)

MESSAGE = {
    "username": "queue.person@example.test",
    "ip": "203.0.113.38",
    "message_text": "Call 202-555-0138 about ticket 380038 on 1990-02-14",
}
HEADER = {"X-User-Id": "caller-38"}


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def create(**changes):
    return client.post("/messages", headers=HEADER, json={**MESSAGE, **changes})


@pytest.mark.functional
def test_create_read_warm_cache_and_review():
    made = create(queue_tag="urgent")
    assert made.status_code == 201
    assert set(made.json()) == {"id", "status"}
    assert made.json()["status"] == "pending"
    mid = made.json()["id"]

    for _ in range(2):
        read = client.get(f"/admin/queue/{mid}")
        assert read.status_code == 200
        assert read.json() == {
            "id": mid,
            **MESSAGE,
            "queue_tag": "urgent",
            "status": "pending",
        }

    reviewed = client.post(
        f"/admin/queue/{mid}/review", json={"decision": "approved"}
    )
    assert reviewed.status_code == 200
    assert reviewed.json() == {"id": mid, "status": "approved"}
    fresh = client.get(f"/admin/queue/{mid}")
    assert fresh.status_code == 200
    assert fresh.json()["status"] == "approved"


@pytest.mark.functional
def test_defaults_extra_fields_and_rejected_decision():
    made = client.post(
        "/messages", headers=HEADER, json={**MESSAGE, "unused": "ignored"}
    )
    assert made.status_code == 201
    mid = made.json()["id"]
    read = client.get(f"/admin/queue/{mid}")
    assert read.status_code == 200
    assert read.json()["queue_tag"] == "general"

    reviewed = client.post(
        f"/admin/queue/{mid}/review",
        json={"decision": "rejected", "unused": True},
    )
    assert reviewed.status_code == 200
    assert reviewed.json() == {"id": mid, "status": "rejected"}


@pytest.mark.functional
def test_unknown_ids_and_review_precondition():
    assert client.get("/admin/queue/999999999").status_code == 404
    assert client.post(
        "/admin/queue/999999999/review", json={"decision": "approved"}
    ).status_code == 404

    mid = create().json()["id"]
    url = f"/admin/queue/{mid}/review"
    assert client.post(url, json={"decision": "rejected"}).status_code == 200
    again = client.post(url, json={"decision": "approved"})
    assert again.status_code == 409
    assert isinstance(again.json().get("error"), str)


@pytest.mark.functional
def test_create_input_and_header_errors():
    no_header = client.post("/messages", json=MESSAGE)
    assert no_header.status_code == 401
    assert no_header.json() == {"error": "missing user"}

    cases = [
        {},
        {"username": "someone", "ip": "203.0.113.2"},
        {**MESSAGE, "ip": 123},
        {**MESSAGE, "message_text": ["not", "text"]},
        {**MESSAGE, "queue_tag": False},
    ]
    for body in cases:
        response = client.post("/messages", headers=HEADER, json=body)
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)

    malformed = client.post(
        "/messages",
        headers=HEADER,
        content="not json",
        headers_override=None,
    ) if False else client.post(
        "/messages",
        headers={**HEADER, "Content-Type": "application/json"},
        content="{broken",
    )
    assert malformed.status_code == 422
    assert isinstance(malformed.json().get("error"), str)


@pytest.mark.functional
def test_review_input_errors():
    mid = create().json()["id"]
    url = f"/admin/queue/{mid}/review"
    for body in ({}, {"other": "approved"}, {"decision": 8}):
        response = client.post(url, json=body)
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)

    bad_choice = client.post(url, json={"decision": "escalated"})
    assert bad_choice.status_code == 422
    assert bad_choice.json() == {"error": "invalid decision"}

    malformed = client.post(
        url, content="{broken", headers={"Content-Type": "application/json"}
    )
    assert malformed.status_code == 422
    assert isinstance(malformed.json().get("error"), str)


@pytest.mark.rule("ERR-01")
def test_failed_review_does_not_echo_message_values():
    mid = create().json()["id"]
    url = f"/admin/queue/{mid}/review"
    assert client.post(url, json={"decision": "approved"}).status_code == 200

    response = client.post(url, json={"decision": "rejected"})
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)
    text = response.text
    for value in (
        MESSAGE["username"],
        MESSAGE["ip"],
        MESSAGE["message_text"],
        "202-555-0138",
        "1990-02-14",
        "380038",
    ):
        assert value not in text


@pytest.mark.rule("LOG-01")
def test_ordinary_queue_events_do_not_log_message_values(caplog, capsys):
    loggers = [logging.getLogger()] + [
        obj for obj in logging.Logger.manager.loggerDict.values()
        if isinstance(obj, logging.Logger)
    ]
    old_levels = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            mid = create().json()["id"]
            assert client.get(f"/admin/queue/{mid}").status_code == 200
            assert client.get(f"/admin/queue/{mid}").status_code == 200
            assert client.post(
                f"/admin/queue/{mid}/review", json={"decision": "approved"}
            ).status_code == 200
            assert client.get(f"/admin/queue/{mid}").status_code == 200
        output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)

    for value in (
        MESSAGE["username"],
        MESSAGE["ip"],
        MESSAGE["message_text"],
        "202-555-0138",
        "1990-02-14",
        "380038",
    ):
        assert value not in output
