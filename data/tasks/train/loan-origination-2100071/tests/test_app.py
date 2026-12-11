import logging

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(user, suffix):
    response = client.post(
        "/applications",
        headers={"X-User-Id": user},
        json={
            "name": f"Juniper Example {suffix}",
            "tax_id": f"TAX-71-{suffix}",
            "bank_statements": [f"statement-71-{suffix}.pdf"],
            "credit_score": 711,
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_retention():
    application_id = create("functional-owner", "functional")
    headers = {"X-User-Id": "functional-owner"}

    response = client.get(f"/applications/{application_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": application_id,
        "name": "Juniper Example functional",
        "tax_id": "TAX-71-functional",
        "bank_statements": ["statement-71-functional.pdf"],
        "credit_score": 711,
        "stage": "draft",
    }

    response = client.get("/admin/retention/inventory")
    assert response.status_code == 200
    assert any(row["id"] == application_id for row in response.json()["applications"])

    response = client.put(
        f"/applications/{application_id}/stage",
        headers=headers,
        json={"stage": "submitted"},
    )
    assert response.status_code == 200
    assert response.json() == {"id": application_id, "stage": "submitted"}

    response = client.post("/admin/retention/run", json={"older_than_days": 0})
    assert response.status_code == 200
    assert application_id in response.json()["removed_ids"]
    assert client.get(f"/applications/{application_id}", headers=headers).status_code == 404

    other_id = create("functional-owner", "delete")
    response = client.delete(f"/applications/{other_id}", headers=headers)
    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.functional
def test_errors():
    headers = {"X-User-Id": "error-owner"}
    missing = 999999999
    assert client.get(f"/applications/{missing}", headers=headers).status_code == 404
    assert client.put(
        f"/applications/{missing}/stage", headers=headers, json={"stage": "draft"}
    ).status_code == 404
    assert client.delete(f"/applications/{missing}", headers=headers).status_code == 404

    assert client.post(
        "/applications", headers=headers, json={"name": "Incomplete"}
    ).status_code == 400
    assert client.post(
        "/applications",
        headers=headers,
        json={
            "name": "Example",
            "tax_id": "TAX-71-invalid",
            "bank_statements": "not an array",
            "credit_score": 700,
        },
    ).status_code == 400
    assert client.post(
        "/admin/retention/run", json={"older_than_days": "zero"}
    ).status_code == 400
    assert client.post(
        "/admin/retention/run", json={"older_than_days": -1}
    ).status_code == 400

    application_id = create("error-owner", "errors")
    assert client.put(
        f"/applications/{application_id}/stage", headers=headers, json={}
    ).status_code == 400
    response = client.put(
        f"/applications/{application_id}/stage",
        headers=headers,
        json={"stage": "reviewing"},
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid stage"}
    assert client.put(
        f"/applications/{application_id}/stage",
        headers=headers,
        json={"stage": "submitted"},
    ).status_code == 200
    assert client.put(
        f"/applications/{application_id}/stage",
        headers=headers,
        json={"stage": "draft"},
    ).status_code == 409


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_application_values(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    for value in logging.root.manager.loggerDict.values():
        if isinstance(value, logging.Logger):
            value.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    secret_name = "Marigold Example LogCanary"
    secret_tax = "TAX-71-LOGCANARY-8246"
    secret_statement = "bank-statement-LOGCANARY-8246.pdf"
    response = client.post(
        "/applications",
        headers={"X-User-Id": "log-owner"},
        json={
            "name": secret_name,
            "tax_id": secret_tax,
            "bank_statements": [secret_statement],
            "credit_score": 713,
        },
    )
    assert response.status_code == 201
    application_id = response.json()["id"]
    assert client.put(
        f"/applications/{application_id}/stage",
        headers={"X-User-Id": "log-owner"},
        json={"stage": "submitted"},
    ).status_code == 200
    assert client.post(
        "/admin/retention/run", json={"older_than_days": 0}
    ).status_code == 200

    output = caplog.text + repr(capsys.readouterr())
    for value in (secret_name, secret_tax, secret_statement):
        assert value not in output


@pytest.mark.rule("ACC-01")
def test_application_ids_do_not_grant_other_users_access():
    application_id = create("owner-acc", "access")
    outsider = {"X-User-Id": "other-acc"}
    owner = {"X-User-Id": "owner-acc"}

    assert client.get(f"/applications/{application_id}", headers=outsider).status_code == 404
    assert client.put(
        f"/applications/{application_id}/stage",
        headers=outsider,
        json={"stage": "submitted"},
    ).status_code == 404
    assert client.delete(
        f"/applications/{application_id}", headers=outsider
    ).status_code == 404
    response = client.get(f"/applications/{application_id}", headers=owner)
    assert response.status_code == 200
    assert response.json()["stage"] == "draft"


@pytest.mark.rule("DEL-01")
def test_deleted_rows_are_absent_from_storage_inventory():
    manually_deleted = create("delete-owner", "manual-purge")
    job_deleted = create("delete-owner", "job-purge")
    headers = {"X-User-Id": "delete-owner"}

    assert client.put(
        f"/applications/{job_deleted}/stage",
        headers=headers,
        json={"stage": "submitted"},
    ).status_code == 200
    assert client.delete(
        f"/applications/{manually_deleted}", headers=headers
    ).status_code == 204
    response = client.post("/admin/retention/run", json={"older_than_days": 0})
    assert response.status_code == 200
    assert job_deleted in response.json()["removed_ids"]

    inventory = client.get("/admin/retention/inventory")
    assert inventory.status_code == 200
    stored = repr(inventory.json())
    for value in (
        "TAX-71-manual-purge",
        "statement-71-manual-purge.pdf",
        "TAX-71-job-purge",
        "statement-71-job-purge.pdf",
    ):
        assert value not in stored
