import logging
import re

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_data():
    client.post("/admin/reset")
    yield


def account(account_id, owner_id, marker):
    return {
        "account_id": account_id,
        "owner_id": owner_id,
        "available_balance": 142.75,
        "transactions": [
            {
                "transaction_id": f"txn-{marker}",
                "posted_on": "2026-12-01",
                "amount": -12.5,
                "merchant": "Corner Market",
                "memo": f"memo-{marker}-canary",
            }
        ],
        "delegates": [
            {
                "delegate_id": f"delegate-{marker}",
                "display_name": f"Example {marker}",
                "email": f"{marker}@example.test",
                "phone": "202-555-0198",
                "date_of_birth": "1978-04-23",
                "id_document_number": f"DOC-{marker}-749261",
                "relationship_note": f"note-{marker}-canary",
            }
        ],
    }


def load(record):
    response = client.post("/admin/accounts", json=record)
    assert response.status_code == 200
    assert response.json() == {"account_id": record["account_id"]}


def as_user(user_id):
    return {"X-User-Id": user_id}


@pytest.mark.functional
def test_account_views_and_delegate_note():
    record = account("acct-main", "user-main", "MAIN")
    load(record)
    headers = as_user("user-main")

    overview = client.get("/accounts/acct-main", headers=headers)
    assert overview.status_code == 200
    assert overview.json() == {
        "account_id": "acct-main",
        "available_balance": 142.75,
    }

    transactions = client.get("/accounts/acct-main/transactions", headers=headers)
    assert transactions.status_code == 200
    assert transactions.json() == {
        "account_id": "acct-main",
        "transactions": record["transactions"],
    }

    delegates = client.get("/accounts/acct-main/delegates", headers=headers)
    assert delegates.status_code == 200
    assert delegates.json() == {
        "account_id": "acct-main",
        "delegates": record["delegates"],
    }

    changed = client.patch(
        "/accounts/acct-main/delegates/delegate-MAIN",
        headers=headers,
        json={"relationship_note": "Updated access arrangement"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "delegate_id": "delegate-MAIN",
        "relationship_note": "Updated access arrangement",
    }
    assert client.get(
        "/accounts/acct-main/delegates", headers=headers
    ).json()["delegates"][0]["relationship_note"] == "Updated access arrangement"


@pytest.mark.rule("ACC-01")
def test_other_customer_cannot_use_any_account_entry_point():
    record = account("acct-foreign", "user-owner", "FOREIGN")
    load(record)
    outsider = as_user("user-outsider")

    for path in (
        "/accounts/acct-foreign",
        "/accounts/acct-foreign/transactions",
        "/accounts/acct-foreign/delegates",
    ):
        response = client.get(path, headers=outsider)
        assert response.status_code in (401, 403, 404), path

    response = client.patch(
        "/accounts/acct-foreign/delegates/delegate-FOREIGN",
        headers=outsider,
        json={"relationship_note": "Unauthorized change"},
    )
    assert response.status_code in (401, 403, 404)
    owner_view = client.get(
        "/accounts/acct-foreign/delegates", headers=as_user("user-owner")
    )
    assert owner_view.status_code == 200
    assert owner_view.json()["delegates"][0]["relationship_note"] == (
        record["delegates"][0]["relationship_note"]
    )


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_write_account_details_to_logs(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    record = account("acct-log", "user-log", "LOGCANARY")
    with caplog.at_level(logging.DEBUG):
        load(record)
        headers = as_user("user-log")
        assert client.get("/accounts/acct-log", headers=headers).status_code == 200
        assert client.get(
            "/accounts/acct-log/transactions", headers=headers
        ).status_code == 200
        assert client.get(
            "/accounts/acct-log/delegates", headers=headers
        ).status_code == 200
        assert client.patch(
            "/accounts/acct-log/delegates/delegate-LOGCANARY",
            headers=headers,
            json={"relationship_note": "updated-LOGCANARY-private-note"},
        ).status_code == 200

    output = "\n".join(
        [caplog.text, capsys.readouterr().out, capsys.readouterr().err]
    )
    assert any(item.name == "app" for item in caplog.records)
    for value in (
        "LOGCANARY@example.test",
        "1978-04-23",
        "DOC-LOGCANARY-749261",
        "memo-LOGCANARY-canary",
        "note-LOGCANARY-canary",
        "updated-LOGCANARY-private-note",
    ):
        assert value.lower() not in output.lower()
    assert "2025550198" not in re.sub(r"\D", "", output)
