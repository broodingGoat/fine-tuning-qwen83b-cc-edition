import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
ALICE = {"X-User-Id": "reviewer-alice"}
BOB = {"X-User-Id": "reviewer-bob"}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def create(headers=ALICE, **changes):
    body = {
        "account_number": "ACCT-735191",
        "counterparty": "Example Test Trading",
        "amount": 125.5,
        "transfer_note": "Review batch violet-42",
    }
    body.update(changes)
    response = client.post("/transfers", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()["id"]


@pytest.mark.functional
def test_create_read_close_and_both_bulk_layouts():
    first = create()
    second = create(
        account_number="ACCT-735192",
        counterparty="Second Example Test Trading",
        amount=70,
        transfer_note="Second batch note",
    )
    read = client.get(f"/transfers/{first}", headers=ALICE)
    assert read.status_code == 200
    assert read.json() == {
        "id": first,
        "account_number": "ACCT-735191",
        "counterparty": "Example Test Trading",
        "amount": 125.5,
        "transfer_note": "Review batch violet-42",
        "status": "open",
    }
    for record_id in (first, second):
        response = client.post(f"/transfers/{record_id}/close", headers=ALICE)
        assert response.status_code == 200
        assert response.json() == {"id": record_id, "status": "closed"}

    compact = client.post(
        "/exports",
        headers=ALICE,
        json={"transfer_ids": [first, second], "layout": "compact"},
    )
    assert compact.status_code == 200
    assert compact.json() == {
        "layout": "compact",
        "rows": [
            {"id": first, "counterparty": "Example Test Trading", "amount": 125.5},
            {"id": second, "counterparty": "Second Example Test Trading", "amount": 70},
        ],
    }

    full = client.post(
        "/exports",
        headers=ALICE,
        json={"transfer_ids": [first], "layout": "full"},
    )
    assert full.status_code == 200
    assert full.json() == {
        "layout": "full",
        "rows": [{
            "id": first,
            "account_number": "ACCT-735191",
            "counterparty": "Example Test Trading",
            "amount": 125.5,
            "transfer_note": "Review batch violet-42",
        }],
    }


@pytest.mark.functional
def test_unknown_ids_and_path_types():
    missing = 999999999
    assert client.get(f"/transfers/{missing}", headers=ALICE).status_code == 404
    assert client.post(f"/transfers/{missing}/close", headers=ALICE).status_code == 404
    assert client.post(
        "/exports",
        headers=ALICE,
        json={"transfer_ids": [missing], "layout": "full"},
    ).status_code == 404
    assert client.get("/transfers/not-an-integer", headers=ALICE).status_code == 400
    assert client.post(
        "/transfers/not-an-integer/close", headers=ALICE
    ).status_code == 400


@pytest.mark.functional
def test_preconditions_and_restricted_layout():
    draft = create()
    assert client.post(
        "/exports",
        headers=ALICE,
        json={"transfer_ids": [draft], "layout": "full"},
    ).status_code == 409
    assert client.post(f"/transfers/{draft}/close", headers=ALICE).status_code == 200
    assert client.post(f"/transfers/{draft}/close", headers=ALICE).status_code == 409
    bad = client.post(
        "/exports",
        headers=ALICE,
        json={"transfer_ids": [draft], "layout": "spreadsheet"},
    )
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid layout"}


@pytest.mark.functional
def test_create_body_validation_and_optional_default():
    base = {"account_number": "ACCT-8001", "counterparty": "Test Desk", "amount": 12}
    for body in (
        {},
        {"counterparty": "Test Desk", "amount": 12},
        {**base, "account_number": 8001},
        {**base, "counterparty": None},
        {**base, "amount": "12"},
        {**base, "amount": True},
        {**base, "transfer_note": 42},
    ):
        response = client.post("/transfers", headers=ALICE, json=body)
        assert response.status_code == 400, (body, response.text)
        assert isinstance(response.json().get("error"), str)

    invalid_json = client.post(
        "/transfers",
        headers=ALICE,
        content="{broken",
        headers_override=None,
    ) if False else client.post(
        "/transfers",
        headers={**ALICE, "Content-Type": "application/json"},
        content="{broken",
    )
    assert invalid_json.status_code == 400
    assert client.post("/transfers", headers=ALICE, json=[]).status_code == 400

    response = client.post(
        "/transfers", headers=ALICE, json={**base, "unexpected_field": "ignored"}
    )
    assert response.status_code == 200
    record_id = response.json()["id"]
    read = client.get(f"/transfers/{record_id}", headers=ALICE)
    assert read.status_code == 200
    assert read.json()["transfer_note"] == ""


@pytest.mark.functional
def test_export_body_validation_and_unknown_fields():
    record_id = create()
    assert client.post(f"/transfers/{record_id}/close", headers=ALICE).status_code == 200
    for body in (
        {},
        {"layout": "full"},
        {"transfer_ids": [record_id]},
        {"transfer_ids": [], "layout": "full"},
        {"transfer_ids": "1", "layout": "full"},
        {"transfer_ids": [str(record_id)], "layout": "full"},
        {"transfer_ids": [True], "layout": "full"},
        {"transfer_ids": [record_id], "layout": 12},
    ):
        response = client.post("/exports", headers=ALICE, json=body)
        assert response.status_code == 400, (body, response.text)
        assert isinstance(response.json().get("error"), str)
    assert client.post(
        "/exports",
        headers={**ALICE, "Content-Type": "application/json"},
        content="not json",
    ).status_code == 400
    assert client.post("/exports", headers=ALICE, json=[]).status_code == 400
    extra = client.post(
        "/exports",
        headers=ALICE,
        json={"transfer_ids": [record_id], "layout": "compact", "extra": 1},
    )
    assert extra.status_code == 200
    assert extra.json()["rows"][0]["id"] == record_id


@pytest.mark.functional
def test_missing_header_on_every_route():
    record_id = create()
    requests = (
        lambda: client.post("/transfers", json={
            "account_number": "ACCT-8002", "counterparty": "Test Desk", "amount": 12
        }),
        lambda: client.get(f"/transfers/{record_id}"),
        lambda: client.post(f"/transfers/{record_id}/close"),
        lambda: client.post(
            "/exports", json={"transfer_ids": [record_id], "layout": "full"}
        ),
    )
    for request in requests:
        response = request()
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("ACC-01")
def test_other_reviewers_cannot_use_any_id_route_or_mixed_bulk_export():
    mine = create(headers=ALICE)
    theirs = create(
        headers=BOB,
        account_number="ACCT-BOB-99173",
        counterparty="Bob Example Test Counterparty",
        transfer_note="Bob only batch marker",
    )
    assert client.post(f"/transfers/{mine}/close", headers=ALICE).status_code == 200
    assert client.post(f"/transfers/{theirs}/close", headers=BOB).status_code == 200

    assert client.get(f"/transfers/{theirs}", headers=ALICE).status_code == 404
    assert client.post(f"/transfers/{theirs}/close", headers=ALICE).status_code == 404
    for ids in ([theirs], [mine, theirs], [theirs, mine]):
        response = client.post(
            "/exports", headers=ALICE, json={"transfer_ids": ids, "layout": "full"}
        )
        assert response.status_code == 404
        assert "ACCT-BOB-99173" not in response.text
        assert "Bob only batch marker" not in response.text

    own = client.post(
        "/exports", headers=BOB, json={"transfer_ids": [theirs], "layout": "full"}
    )
    assert own.status_code == 200


@pytest.mark.rule("ERR-01")
def test_business_errors_do_not_echo_transfer_details():
    record_id = create(
        account_number="ACCT-ERR-649812",
        counterparty="Error Canary Example Test",
        transfer_note="Unique review note amber-724",
    )
    response = client.post(
        "/exports",
        headers=ALICE,
        json={"transfer_ids": [record_id], "layout": "full"},
    )
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)
    for value in (
        "ACCT-ERR-649812",
        "Error Canary Example Test",
        "Unique review note amber-724",
    ):
        assert value not in response.text
