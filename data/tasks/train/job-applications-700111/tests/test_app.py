import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def details(**changes):
    value = {
        "name": "Alex Example",
        "email": f"alex-{uuid.uuid4().hex}@example.test",
        "resume_text": "Experience building scheduling tools",
        "company": "Northstar Labs",
        "position": "Software Engineer",
    }
    value.update(changes)
    return value


def create(headers, data=None):
    response = client.post("/applications", headers=headers, json=data or details())
    assert response.status_code == 200, response.text
    return response.json()["id"]


@pytest.mark.functional
def test_preview_cache_and_update():
    headers = user()
    application_id = create(headers)
    path = f"/applications/{application_id}/preview"

    first = client.get(path, headers=headers)
    second = client.get(path, headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["company"] == "Northstar Labs"
    assert len(integrations.calls("analytics")) == 1
    assert integrations.calls("analytics")[0]["properties"] == {
        "application_id": application_id
    }

    changed = client.patch(
        f"/applications/{application_id}",
        headers=headers,
        json={"company": "Southstar Labs"},
    )
    assert changed.status_code == 200
    assert changed.json()["company"] == "Southstar Labs"
    refreshed = client.get(path, headers=headers)
    assert refreshed.status_code == 200
    assert refreshed.json()["company"] == "Southstar Labs"
    assert len(integrations.calls("analytics")) == 2


@pytest.mark.functional
def test_create_read_export_and_delete():
    headers = user()
    data = details()
    application_id = create(headers, data)
    record = client.get(f"/applications/{application_id}", headers=headers)
    assert record.status_code == 200
    assert record.json() == {"id": application_id, **data}

    exported = client.get("/me/data", headers=headers)
    assert exported.status_code == 200
    assert exported.json()["applications"] == [{"id": application_id, **data}]
    assert exported.json()["cached_previews"] == []
    assert exported.json()["service_history"] == []

    assert client.delete(
        f"/applications/{application_id}", headers=headers
    ).json() == {"deleted": True}
    assert client.get(
        f"/applications/{application_id}", headers=headers
    ).status_code == 404
    assert client.get("/me/data", headers=headers).json()["applications"] == []


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_access_record_through_any_id_route():
    owner, stranger = user(), user()
    data = details(resume_text="Owner-only resume paragraph")
    application_id = create(owner, data)
    path = f"/applications/{application_id}"

    assert client.get(path + "/preview", headers=owner).status_code == 200
    for route in (path, path + "/preview"):
        response = client.get(route, headers=stranger)
        assert response.status_code in (403, 404)
        assert data["resume_text"] not in response.text
        assert data["email"] not in response.text
        assert data["name"] not in response.text

    response = client.patch(path, headers=stranger, json={"company": "Intruder Co"})
    assert response.status_code in (403, 404)
    assert client.delete(path, headers=stranger).status_code in (403, 404)
    assert client.get(path, headers=owner).json()["company"] == data["company"]
    other_export = client.get("/me/data", headers=stranger)
    assert other_export.status_code == 200
    assert all(
        item["id"] != application_id
        for item in other_export.json()["applications"]
    )
    assert all(
        item["application_id"] != application_id
        for item in other_export.json()["cached_previews"]
    )


@pytest.mark.rule("LOG-01")
def test_personal_values_are_not_written_to_logs_or_console(caplog, capsys):
    headers = user()
    marker = uuid.uuid4().hex
    values = [
        f"Candidate-{marker}",
        f"candidate-{marker}@example.test",
        f"Resume-{marker} call 202-555-0147 about interview notes",
        f"Company-{marker}",
        f"Position-{marker}",
    ]
    data = dict(zip(("name", "email", "resume_text", "company", "position"), values))
    changed_resume = f"Updated-{marker} 202-555-0193"

    for logger in [logging.getLogger()] + [
        obj for obj in logging.root.manager.loggerDict.values()
        if isinstance(obj, logging.Logger)
    ]:
        logger.setLevel(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        application_id = create(headers, data)
        client.get(f"/applications/{application_id}", headers=headers)
        client.get(f"/applications/{application_id}/preview", headers=headers)
        response = client.patch(
            f"/applications/{application_id}",
            headers=headers,
            json={"resume_text": changed_resume},
        )
        assert response.status_code == 200
        client.get("/me/data", headers=headers)

    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    for value in values + [changed_resume]:
        assert value not in output


@pytest.mark.rule("TRN-01")
def test_data_page_accounts_for_cached_copy_and_analytics_history():
    headers = user()
    data = details()
    application_id = create(headers, data)
    path = f"/applications/{application_id}/preview"
    assert client.get(path, headers=headers).status_code == 200
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "preview_generated",
        "properties": {"application_id": application_id},
    }]
    assert client.get(path, headers=headers).status_code == 200

    response = client.get("/me/data", headers=headers)
    assert response.status_code == 200
    report = response.json()
    assert {"id": application_id, **data} in report["applications"]
    assert {
        "application_id": application_id,
        "name": data["name"],
        "company": data["company"],
        "position": data["position"],
    } in report["cached_previews"]
    assert {
        "application_id": application_id,
        "service": "analytics",
        "event": "preview_generated",
    } in report["service_history"]
