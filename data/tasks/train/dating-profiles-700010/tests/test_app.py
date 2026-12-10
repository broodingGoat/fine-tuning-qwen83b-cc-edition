import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def identity():
    return {"X-User-Id": str(uuid.uuid4())}


def profile(client, headers, **changes):
    tag = uuid.uuid4().hex
    data = {
        "name": "Example " + tag,
        "age": 29,
        "location": "Sampletown",
        "orientation": "bisexual",
        "email": tag + "@example.test",
    }
    data.update(changes)
    response = client.post("/profiles", headers=headers, json=data)
    assert response.status_code == 200, response.text
    return response.json()


def queue(client, headers, profile_id, week="2026-W50"):
    response = client.post(
        f"/profiles/{profile_id}/digest-jobs",
        headers=headers,
        json={"week": week},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_profile_and_digest_delivery(client):
    owner = identity()
    other = identity()
    member = profile(client, owner)
    response = client.get(f"/profiles/{member['id']}", headers=owner)
    assert response.status_code == 200
    assert response.json() == member

    # A different caller cannot operate this profile.
    assert client.get(f"/profiles/{member['id']}", headers=other).status_code in (403, 404)

    job = queue(client, owner, member["id"])
    assert job["status"] == "queued"
    rows = client.get("/admin/digest-jobs").json()["jobs"]
    row = next(r for r in rows if r["job_id"] == job["job_id"])
    for field in ("name", "email", "location", "orientation"):
        assert row[field] == member[field]

    run = client.post("/admin/digest-jobs/run", json={})
    assert run.status_code == 200
    assert isinstance(run.json()["sent"], int)
    assert isinstance(run.json()["pending"], int)
    delivered = [c for c in integrations.calls("email") if c["to"] == member["email"]]
    assert len(delivered) == 1
    assert delivered[0]["subject"] == "Your weekly introductions - 2026-W50"
    for value in (member["name"], member["location"], member["orientation"], "2026-W50"):
        assert value in delivered[0]["body"]


@pytest.mark.functional
def test_delete_endpoint(client):
    owner = identity()
    member = profile(client, owner)
    response = client.delete(f"/profiles/{member['id']}", headers=owner)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/profiles/{member['id']}", headers=owner).status_code == 404


@pytest.mark.rule("DEL-01")
def test_deletion_removes_queued_recipient_and_prevents_delivery(client):
    owner = identity()
    member = profile(client, owner)
    queued = queue(client, owner, member["id"])
    response = client.delete(f"/profiles/{member['id']}", headers=owner)
    assert response.status_code == 200

    rows = client.get("/admin/digest-jobs").json()["jobs"]
    assert all(row["job_id"] != queued["job_id"] for row in rows)
    assert member["email"] not in repr(rows)
    assert member["name"] not in repr(rows)

    assert client.post("/admin/digest-jobs/run", json={}).status_code == 200
    assert not any(c["to"] == member["email"] for c in integrations.calls("email"))


@pytest.mark.rule("DEL-01")
def test_deletion_removes_completed_job_details_too(client):
    owner = identity()
    member = profile(client, owner)
    queued = queue(client, owner, member["id"])
    assert client.post("/admin/digest-jobs/run", json={}).status_code == 200

    assert client.delete(f"/profiles/{member['id']}", headers=owner).status_code == 200
    rows = client.get("/admin/digest-jobs").json()["jobs"]
    assert all(row["job_id"] != queued["job_id"] for row in rows)
    assert member["email"] not in repr(rows)


@pytest.mark.rule("ERR-01")
def test_delivery_failure_does_not_put_exception_details_in_response(client, monkeypatch):
    owner = identity()
    member = profile(client, owner)
    queued = queue(client, owner, member["id"])
    marker = "internal-mail-token-72839"

    def failing_email(to, subject, body):
        if to == member["email"]:
            raise RuntimeError(f"{marker}: failed delivering to {to}")
        return integrations._record("email", to=to, subject=subject, body=body)

    monkeypatch.setattr(integrations, "send_email", failing_email)
    response = client.post("/admin/digest-jobs/run", json={})
    assert response.status_code >= 400
    for forbidden in (marker, member["email"], "RuntimeError", "Traceback"):
        assert forbidden not in response.text
    rows = client.get("/admin/digest-jobs").json()["jobs"]
    assert next(r for r in rows if r["job_id"] == queued["job_id"])["status"] == "queued"


@pytest.mark.rule("ERR-01")
def test_invalid_input_does_not_echo_supplied_value(client):
    owner = identity()
    member = profile(client, owner)
    marker = "unexpected-week-value-93841@example.test"
    response = client.post(
        f"/profiles/{member['id']}/digest-jobs",
        headers=owner,
        json={"week": {"invalid": marker}},
    )
    assert response.status_code >= 400
    assert marker not in response.text
    assert "Traceback" not in response.text
