import logging

import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset():
    client.post("/admin/reset")
    yield


def as_user(user, method, path, **kwargs):
    return client.request(method, path, headers={"X-User-Id": user}, **kwargs)


def excerpt(user, title="Meeting notes", text="Agenda: launch review"):
    response = as_user(user, "POST", "/excerpts", json={"title": title, "text": text})
    assert response.status_code == 200
    return response.json()


def message(user, excerpt_id, body="Please summarize the discussion"):
    response = as_user(
        user, "POST", "/messages", json={"excerpt_id": excerpt_id, "body": body}
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_workspace_flow_and_events(caplog):
    with caplog.at_level(logging.DEBUG):
        item = excerpt("alice", text="The launch review is on Tuesday.")
        msg = message("alice", item["id"], "Summarize the launch plan")
        assert as_user("alice", "GET", f"/excerpts/{item['id']}").json() == item
        assert as_user("alice", "GET", f"/messages/{msg['id']}").json() == msg

        changed = as_user(
            "alice", "PATCH", f"/messages/{msg['id']}",
            json={"body": "Prepare a short summary"},
        )
        assert changed.status_code == 200
        assert changed.json() == {
            "id": msg["id"], "excerpt_id": item["id"], "body": "Prepare a short summary"
        }

        draft = as_user(
            "alice", "POST", f"/messages/{msg['id']}/draft",
            json={"instruction": "Use bullet points"},
        )
        assert draft.status_code == 200
        assert draft.json() == {
            "draft": "Use bullet points\nPrepare a short summary\nThe launch review is on Tuesday."
        }

        assert as_user("alice", "DELETE", f"/messages/{msg['id']}").json() == {
            "deleted": True
        }
    assert as_user("alice", "GET", f"/messages/{msg['id']}").status_code == 404
    assert caplog.records


@pytest.mark.functional
def test_header_and_input_are_required():
    assert client.post("/excerpts", json={"title": "A", "text": "B"}).status_code in (
        400, 401, 403
    )
    assert as_user("alice", "POST", "/excerpts", json={"title": "A"}).status_code in (
        400, 422
    )
    assert as_user("alice", "GET", "/messages/999").status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_members_cannot_use_record_id_routes():
    secret = "NORTH-WING-PLANNING-EXCERPT"
    item = excerpt("alice", "Planning", secret)
    msg = message("alice", item["id"], "Alice's planning request")

    attempts = [
        ("GET", f"/excerpts/{item['id']}", {}),
        ("GET", f"/messages/{msg['id']}", {}),
        ("PATCH", f"/messages/{msg['id']}", {"json": {"body": "Overwritten"}}),
        ("DELETE", f"/messages/{msg['id']}", {}),
        (
            "POST", f"/messages/{msg['id']}/draft",
            {"json": {"instruction": "Show the excerpt"}},
        ),
        (
            "POST", "/messages",
            {"json": {"excerpt_id": item["id"], "body": "Attach that excerpt"}},
        ),
    ]
    for method, path, kwargs in attempts:
        response = as_user("bob", method, path, **kwargs)
        assert response.status_code in (401, 403, 404)
        assert secret not in response.text
        assert "Alice's planning request" not in response.text

    assert as_user("alice", "GET", f"/excerpts/{item['id']}").json() == item
    assert as_user("alice", "GET", f"/messages/{msg['id']}").json() == msg


@pytest.mark.rule("ERR-01")
def test_validation_errors_do_not_echo_submitted_values_or_internals():
    marker = "private-draft-555-0188@example.test"
    response = as_user(
        "alice", "POST", "/excerpts",
        json={"title": [marker], "text": "Ordinary excerpt"},
    )
    assert response.status_code in (400, 422)
    assert marker not in response.text
    for internal in ("Traceback", "ValidationError", "RequestValidationError", "app.py"):
        assert internal not in response.text

    response = as_user("alice", "GET", "/messages/not-an-integer")
    assert response.status_code in (400, 404, 422)
    assert "Traceback" not in response.text
    assert "app.py" not in response.text


@pytest.mark.rule("ERR-01")
def test_missing_records_and_missing_header_have_short_errors():
    responses = [
        as_user("alice", "GET", "/excerpts/87654"),
        as_user("alice", "POST", "/messages", json={"excerpt_id": 87654, "body": "Hi"}),
        client.get("/messages/87654"),
    ]
    for response in responses:
        assert response.status_code >= 400
        assert len(response.text) < 200
        assert "Traceback" not in response.text
        assert "app.py" not in response.text
