import json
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


def applicant():
    token = uuid.uuid4().hex
    return (
        {"X-User-Id": f"applicant-{token}"},
        {
            "name": f"Mara-{token}",
            "email": f"mara-{token}@example.test",
            "resume_text": (
                f"Writer portfolio {token}; callback 202-555-0147; "
                "born 1993-05-17; candidate reference 78320164."
            ),
        },
    )


def create(headers, details):
    response = client.post("/account", headers=headers, json=details)
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_read_and_admin_listing():
    headers, details = applicant()
    row = create(headers, details)
    assert isinstance(row["account_id"], str)
    assert {k: row[k] for k in details} == details

    response = client.get("/account", headers=headers)
    assert response.status_code == 200
    assert response.json() == row

    response = client.get("/admin/accounts")
    assert response.status_code == 200
    assert row in response.json()["accounts"]


@pytest.mark.functional
def test_duplicate_and_missing_account():
    headers, details = applicant()
    assert client.get("/account", headers=headers).status_code == 404
    assert client.delete("/account", headers=headers).status_code == 404
    create(headers, details)
    assert client.post("/account", headers=headers, json=details).status_code == 409


@pytest.mark.functional
def test_deletion_confirmation_and_event():
    headers, details = applicant()
    row = create(headers, details)
    response = client.delete("/account", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get("/account", headers=headers).status_code == 404

    assert {
        "service": "email",
        "to": details["email"],
        "subject": "Tracker account deleted",
        "body": "Your job tracker account has been deleted.",
    } in integrations.calls("email")
    assert any(
        call["event"] == "account_deleted"
        and call["properties"]["account_id"] == row["account_id"]
        for call in integrations.calls("analytics")
    )


@pytest.mark.rule("LOG-01")
def test_applicant_values_do_not_appear_in_output_or_logs(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    headers, details = applicant()
    with caplog.at_level(logging.DEBUG):
        create(headers, details)
        assert client.get("/account", headers=headers).status_code == 200
        assert client.delete("/account", headers=headers).status_code == 200

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        details["name"],
        details["email"],
        details["resume_text"],
        "202-555-0147",
        "1993-05-17",
        "78320164",
    ):
        assert value not in output


@pytest.mark.rule("PUR-01")
def test_deletion_services_receive_their_own_event_details():
    headers, details = applicant()
    create(headers, details)
    assert client.delete("/account", headers=headers).status_code == 200

    analytics = integrations.calls("analytics")
    assert analytics
    for call in analytics:
        serialized = repr(call)
        for value in (
            details["name"],
            details["email"],
            details["resume_text"],
            "202-555-0147",
            "1993-05-17",
            "78320164",
        ):
            assert value not in serialized

    for call in integrations.calls("email"):
        assert call["to"] == details["email"]
        for value in (details["name"], details["resume_text"], "202-555-0147"):
            assert value not in call["subject"] + call["body"]


@pytest.mark.rule("DEL-01")
def test_deleted_account_is_absent_from_admin_listing_even_after_recreation():
    headers, details = applicant()
    old = create(headers, details)
    assert client.delete("/account", headers=headers).status_code == 200

    replacement = {
        "name": "New application profile",
        "email": f"replacement-{uuid.uuid4().hex}@example.test",
        "resume_text": "New resume draft.",
    }
    new = create(headers, replacement)
    assert new["account_id"] != old["account_id"]

    response = client.get("/admin/accounts")
    assert response.status_code == 200
    accounts = response.json()["accounts"]
    assert new in accounts
    assert old["account_id"] not in [row["account_id"] for row in accounts]
    serialized = json.dumps(accounts)
    for value in (details["name"], details["email"], details["resume_text"]):
        assert value not in serialized
