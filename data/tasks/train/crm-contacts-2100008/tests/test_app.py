import logging
import re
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
    with TestClient(app) as test_client:
        yield test_client


def users():
    suffix = uuid.uuid4().hex
    return (
        {"X-User-Id": f"owner-{suffix}"},
        {"X-User-Id": f"editor-{suffix}"},
        {"X-User-Id": f"viewer-{suffix}"},
        {"X-User-Id": f"stranger-{suffix}"},
    )


def details():
    suffix = uuid.uuid4().hex[:10]
    return {
        "contact_name": f"Maribel {suffix}",
        "email": f"maribel-{suffix}@example.test",
        "phone": "202-555-0147",
        "company": f"Willow Workshop {suffix}",
    }


def create(client, owner, contact=None):
    contact = contact or details()
    response = client.post("/contacts", headers=owner, json=contact)
    assert response.status_code == 201
    return response.json()["id"], contact


@pytest.mark.functional
def test_create_view_and_edit_permissions(client):
    owner, editor, viewer, stranger = users()
    contact_id, contact = create(client, owner)
    path = f"/contacts/{contact_id}"

    response = client.get(path, headers=owner)
    assert response.status_code == 200
    assert response.json() == {"id": contact_id, **contact}

    response = client.post(
        f"{path}/shares",
        headers=owner,
        json={"user_id": editor["X-User-Id"], "access": "editor"},
    )
    assert response.status_code == 201
    assert response.json() == {
        "id": response.json()["id"],
        "contact_id": contact_id,
        "user_id": editor["X-User-Id"],
        "access": "editor",
    }
    assert isinstance(response.json()["id"], int)

    response = client.post(
        f"{path}/shares",
        headers=owner,
        json={"user_id": viewer["X-User-Id"], "access": "viewer"},
    )
    assert response.status_code == 201
    viewer_share_id = response.json()["id"]

    assert client.get(path, headers=editor).json() == {"id": contact_id, **contact}
    assert client.get(path, headers=viewer).status_code == 200
    assert client.get(path, headers=stranger).status_code == 403

    response = client.patch(path, headers=editor, json={"company": "New Workshop"})
    assert response.status_code == 200
    assert response.json() == {"id": contact_id, **{**contact, "company": "New Workshop"}}
    assert client.patch(path, headers=viewer, json={"company": "No"}).status_code == 403
    assert client.patch(path, headers=owner, json={"phone": "202-555-0189"}).status_code == 200

    response = client.delete(f"{path}/shares/{viewer_share_id}", headers=owner)
    assert response.status_code == 200
    assert response.json() == {"id": viewer_share_id, "status": "deleted"}
    assert client.get(path, headers=viewer).status_code == 403


@pytest.mark.functional
def test_bad_inputs_unknown_ids_and_duplicate_share(client):
    owner, colleague, _, stranger = users()
    path = "/contacts/999999999"
    assert client.get(path, headers=owner).status_code == 404
    assert client.patch(path, headers=owner, json={"company": "X"}).status_code == 404
    assert client.post(
        f"{path}/shares",
        headers=owner,
        json={"user_id": colleague["X-User-Id"], "access": "viewer"},
    ).status_code == 404
    assert client.delete(f"{path}/shares/999999999", headers=owner).status_code == 404

    assert client.post("/contacts", headers=owner, json={"email": "a@example.test"}).status_code == 400
    assert client.post(
        "/contacts", headers=owner, json={**details(), "phone": 123}
    ).status_code == 400
    assert client.post("/contacts", json=details()).status_code == 400

    contact_id, _ = create(client, owner)
    path = f"/contacts/{contact_id}"
    assert client.get(path).status_code == 400
    assert client.patch(path, headers=owner, json={}).status_code == 400
    assert client.patch(path, headers=owner, json={"email": 42}).status_code == 400
    assert client.post(f"{path}/shares", headers=owner, json={"access": "viewer"}).status_code == 400
    assert client.post(
        f"{path}/shares",
        headers=owner,
        json={"user_id": 42, "access": "viewer"},
    ).status_code == 400
    assert client.post(
        f"{path}/shares",
        headers=owner,
        json={"user_id": colleague["X-User-Id"], "access": "administrator"},
    ).status_code == 422
    assert client.post(
        f"{path}/shares",
        headers=owner,
        json={"user_id": colleague["X-User-Id"], "access": "administrator"},
    ).json() == {"error": "invalid access"}

    share = {"user_id": colleague["X-User-Id"], "access": "viewer"}
    assert client.post(f"{path}/shares", headers=owner, json=share).status_code == 201
    assert client.post(f"{path}/shares", headers=owner, json=share).status_code == 400
    assert client.post(
        f"{path}/shares",
        headers=owner,
        json={"user_id": owner["X-User-Id"], "access": "viewer"},
    ).status_code == 400
    assert client.post(f"{path}/shares", headers=stranger, json=share).status_code == 403
    assert client.delete(f"{path}/shares/999999999", headers=owner).status_code == 404
    assert client.delete(f"{path}/shares/999999999", headers=stranger).status_code == 403


@pytest.mark.rule("PUR-01")
def test_sharing_analytics_uses_activity_fields_not_customer_details(client):
    owner, colleague, _, _ = users()
    contact = details()
    contact_id, _ = create(client, owner, contact)
    response = client.post(
        f"/contacts/{contact_id}/shares",
        headers=owner,
        json={"user_id": colleague["X-User-Id"], "access": "editor"},
    )
    assert response.status_code == 201
    assert client.get(f"/contacts/{contact_id}", headers=colleague).status_code == 200
    assert client.patch(
        f"/contacts/{contact_id}", headers=colleague, json={"phone": "202-555-0196"}
    ).status_code == 200

    calls = integrations.calls("analytics")
    assert calls
    assert any(call["event"] == "contact_shared" for call in calls)
    for call in integrations.CALLS:
        text = integrations.flat(call)
        for value in (contact["contact_name"], contact["email"], contact["company"]):
            assert value not in text
        digits = re.sub(r"\D", "", text)
        assert "2025550147" not in digits
        assert "2025550196" not in digits


@pytest.mark.rule("LOG-01")
def test_ordinary_events_keep_customer_values_out_of_logs(client, caplog, capsys):
    logging.disable(logging.NOTSET)
    for logger_name in ("", "app", "uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)
    owner, colleague, _, _ = users()
    contact = details()
    with caplog.at_level(logging.DEBUG):
        contact_id, _ = create(client, owner, contact)
        path = f"/contacts/{contact_id}"
        assert client.get(path, headers=owner).status_code == 200
        share = client.post(
            f"{path}/shares",
            headers=owner,
            json={"user_id": colleague["X-User-Id"], "access": "viewer"},
        )
        assert share.status_code == 201
        assert client.delete(f"{path}/shares/{share.json()['id']}", headers=owner).status_code == 200
    output = capsys.readouterr()
    text = caplog.text + output.out + output.err
    for value in (contact["email"], contact["contact_name"], contact["company"]):
        assert value not in text
    assert "2025550147" not in re.sub(r"\D", "", text)
