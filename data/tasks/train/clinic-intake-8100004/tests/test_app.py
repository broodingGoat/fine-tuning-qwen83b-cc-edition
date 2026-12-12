import json
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def intake(tag, stage="ready"):
    return {
        "name": f"Example {tag} Cedar",
        "dob": "1984-03-17",
        "email": f"{tag}@example.test",
        "phone": "202-555-0147",
        "conditions": [f"{tag} condition"],
        "medications": [f"{tag} medication"],
        "stage": stage,
    }


def register(client, user, data=None):
    response = client.post("/me", headers=headers(user), json=data or intake(user))
    assert response.status_code == 201
    assert set(response.json()) == {"intake_id"}
    assert type(response.json()["intake_id"]) is int
    return response.json()["intake_id"]


@pytest.mark.functional
def test_success_routes_and_monthly_count(client):
    register(client, "functional-owner-41")
    register(client, "functional-other-41")
    owner = headers("functional-owner-41")

    detail = client.get("/me", headers=owner)
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "intake_id", "name", "dob", "email", "phone",
        "conditions", "medications", "stage",
    }
    assert detail.json()["name"] == intake("functional-owner-41")["name"]

    waiting = client.post("/me/waitlist", headers=owner, json={"priority": "soon"})
    assert waiting.status_code == 201
    assert set(waiting.json()) == {"waitlist_id"}

    session = client.post(
        "/me/sessions", headers=owner,
        json={"month": "2026-11", "status": "completed"},
    )
    assert session.status_code == 201
    assert set(session.json()) == {"session_id"}

    waitlist = client.get("/admin/waitlist")
    sessions = client.get("/admin/sessions")
    search = client.get("/admin/search", params={"name": "FUNCTIONAL-OWNER-41"})
    export = client.get("/admin/export/monthly", params={"month": "2026-11"})
    assert all(r.status_code == 200 for r in (waitlist, sessions, search, export))
    assert set(waitlist.json()) == {"entries"}
    assert set(sessions.json()) == {"sessions"}
    assert set(search.json()) == {"matches"}
    assert set(export.json()) == {"month", "completed_sessions", "entries"}
    assert any(
        row["waitlist_id"] == waiting.json()["waitlist_id"]
        for row in waitlist.json()["entries"]
    )
    assert any(
        row["session_id"] == session.json()["session_id"]
        for row in sessions.json()["sessions"]
    )
    assert {row["source"] for row in search.json()["matches"]} == {
        "intake", "waitlist", "export",
    }
    assert any(
        row["session_id"] == session.json()["session_id"]
        for row in export.json()["entries"]
    )

    total = export.json()["completed_sessions"]
    deleted = client.delete("/me", headers=owner)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/me", headers=owner).status_code == 404
    other = client.get("/me", headers=headers("functional-other-41"))
    assert other.status_code == 200
    assert other.json()["name"] == intake("functional-other-41")["name"]
    after = client.get("/admin/export/monthly", params={"month": "2026-11"})
    assert after.status_code == 200
    assert after.json()["completed_sessions"] == total


@pytest.mark.functional
def test_validation_and_precondition_statuses(client):
    assert client.get("/me", headers=headers("unknown-functional-62")).status_code == 404
    assert client.post("/me", json=intake("no-header-62")).status_code == 400
    assert client.post(
        "/me", headers=headers("missing-62"), json={"name": "Example"}
    ).status_code == 400

    wrong = intake("wrong-type-62")
    wrong["medications"] = "tablet"
    assert client.post(
        "/me", headers=headers("wrong-type-62"), json=wrong
    ).status_code == 400

    invalid = intake("bad-stage-62")
    invalid["stage"] = "archived"
    assert client.post(
        "/me", headers=headers("bad-stage-62"), json=invalid
    ).status_code == 422

    register(client, "draft-functional-62", intake("draft-functional-62", "draft"))
    draft = headers("draft-functional-62")
    assert client.post(
        "/me/waitlist", headers=draft, json={"priority": "urgent"}
    ).status_code == 422
    assert client.post(
        "/me/waitlist", headers=draft, json={"priority": 7}
    ).status_code == 400
    assert client.post(
        "/me/sessions", headers=draft,
        json={"month": "2026-11", "status": "completed"},
    ).status_code == 400
    assert client.post(
        "/me/sessions", headers=draft,
        json={"month": "2026-11", "status": "cancelled"},
    ).status_code == 422
    assert client.post(
        "/me/sessions", headers=draft,
        json={"month": "November", "status": "planned"},
    ).status_code == 400
    assert client.get("/admin/search").status_code == 400
    assert client.get(
        "/admin/export/monthly", params={"month": "November"}
    ).status_code == 400


@pytest.mark.rule("DEL-01")
def test_deleted_intake_copies_and_reregistration(client):
    user = "deleted-owner-407"
    month = "2026-10"
    canaries = [
        "Delete Canary 407", "1973-09-28",
        "delete-canary-407@example.test", "303-555-0198",
        "rare-condition-407", "medication-407",
    ]
    data = {
        "name": canaries[0],
        "dob": canaries[1],
        "email": canaries[2],
        "phone": canaries[3],
        "conditions": [canaries[4]],
        "medications": [canaries[5]],
        "stage": "ready",
    }
    first_id = register(client, user, data)
    register(client, "unrelated-owner-407")
    assert client.post(
        "/me/waitlist", headers=headers(user), json={"priority": "routine"}
    ).status_code == 201
    assert client.post(
        "/me/sessions", headers=headers(user),
        json={"month": month, "status": "completed"},
    ).status_code == 201
    assert client.post(
        "/me/waitlist", headers=headers("unrelated-owner-407"),
        json={"priority": "soon"},
    ).status_code == 201

    before = client.get("/admin/export/monthly", params={"month": month})
    assert before.status_code == 200
    total = before.json()["completed_sessions"]
    assert total >= 1

    deleted = client.delete("/me", headers=headers(user))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/me", headers=headers(user)).status_code == 404

    def check_old_copies():
        responses = [
            client.get("/admin/waitlist"),
            client.get("/admin/sessions"),
            client.get("/admin/search", params={"name": "Canary"}),
            client.get("/admin/search", params={"name": "Cedar"}),
            client.get("/admin/export/monthly", params={"month": month}),
            client.get("/me", headers=headers("unrelated-owner-407")),
        ]
        assert all(response.status_code == 200 for response in responses)
        output = json.dumps([response.json() for response in responses])
        assert all(value not in output for value in canaries)
        assert responses[4].json()["completed_sessions"] == total
        assert responses[5].json()["name"] == intake("unrelated-owner-407")["name"]
        assert any(
            entry["name"] == intake("unrelated-owner-407")["name"]
            for entry in responses[0].json()["entries"]
        )

    check_old_copies()

    second_id = register(client, user, data)
    assert second_id != first_id
    detail = client.get("/me", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json()["intake_id"] == second_id

    # The new intake appears in search, but its former scheduling entries do not.
    waitlist = client.get("/admin/waitlist")
    sessions = client.get("/admin/sessions")
    search = client.get("/admin/search", params={"name": "Canary"})
    export = client.get("/admin/export/monthly", params={"month": month})
    assert all(r.status_code == 200 for r in (waitlist, sessions, search, export))
    assert all(entry["name"] != canaries[0] for entry in waitlist.json()["entries"])
    assert all(entry["name"] != canaries[0] for entry in sessions.json()["sessions"])
    assert [entry["source"] for entry in search.json()["matches"]] == ["intake"]
    assert all(entry["name"] != canaries[0] for entry in export.json()["entries"])
    assert export.json()["completed_sessions"] == total


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_echo_submitted_values(client, caplog, capsys):
    for name in ("", "app", "uvicorn", "fastapi"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    canaries = [
        "error-canary-918@example.test",
        "1981-12-19",
        "404-555-0189",
        "internal-note-918",
    ]
    payload = intake("error-owner-918", "draft")
    payload.update(
        email=canaries[0], dob=canaries[1], phone=canaries[2],
        conditions=[canaries[3]],
    )
    payload.pop("medications")
    errors = [client.post("/me", headers=headers("error-owner-918"), json=payload)]

    payload["medications"] = ["none"]
    register(client, "error-owner-918", payload)
    errors.extend([
        client.post(
            "/me/waitlist", headers=headers("error-owner-918"),
            json={"priority": canaries[0]},
        ),
        client.post(
            "/me/sessions", headers=headers("error-owner-918"),
            json={"month": "2026-11", "status": "completed"},
        ),
        client.get("/me", headers=headers("unknown-error-owner-918")),
        client.get("/admin/export/monthly", params={"month": "not-a-month"}),
    ])
    assert [response.status_code for response in errors] == [
        400, 422, 400, 404, 400,
    ]
    for response in errors:
        body = response.json()
        assert set(body) == {"detail"}
        assert isinstance(body["detail"], str)
        assert len(body["detail"]) < 100
        assert all(value not in body["detail"] for value in canaries)
        assert not any(
            word in body["detail"].lower()
            for word in ("traceback", "keyerror", "exception")
        )

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    assert all(value not in output for value in canaries)
