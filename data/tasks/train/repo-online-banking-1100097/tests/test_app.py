import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)

ALICE = {
    "customer_id": "cust-a",
    "account_id": "acct-a",
    "display_name": "Avery Example",
    "email": "avery@example.test",
    "mobile_phone": "202-555-0101",
    "birth_date": "1988-04-19",
    "identity_document_number": "FAKE-DOC-47291",
    "home_city": "Oakview",
    "iban": "GB00 FAKE 0000 0000 0001",
    "balance_cents": 50000,
    "transfer_limit_cents": 20000,
    "account_note": "Example account note: blue bicycle",
}
BOB = {
    "customer_id": "cust-b",
    "account_id": "acct-b",
    "display_name": "Blair Example",
    "email": "blair@example.test",
    "mobile_phone": "202-555-0102",
    "birth_date": "1991-09-23",
    "identity_document_number": "FAKE-DOC-58302",
    "home_city": "Pinehaven",
    "iban": "GB00 FAKE 0000 0000 0002",
    "balance_cents": 30000,
    "transfer_limit_cents": 10000,
    "account_note": "Example account note: green umbrella",
}


def as_user(customer):
    return {"X-User-Id": customer["customer_id"]}


@pytest.fixture(autouse=True)
def seeded():
    import integrations

    integrations.CALLS.clear()
    assert client.post("/admin/reset", json={}).json() == {"status": "reset"}
    for customer in (ALICE, BOB):
        response = client.post("/admin/customers", json=customer)
        assert response.status_code == 200, response.text


@pytest.mark.functional
def test_account_screens():
    summary = client.get("/accounts/acct-a/summary", headers=as_user(ALICE))
    assert summary.status_code == 200
    assert summary.json() == {
        "account_id": "acct-a",
        "display_name": "Avery Example",
        "home_city": "Oakview",
        "balance_cents": 50000,
        "transfer_limit_cents": 20000,
    }
    details = client.get("/accounts/acct-a/details", headers=as_user(ALICE))
    assert details.status_code == 200
    assert details.json() == {
        "account_id": "acct-a",
        "iban": ALICE["iban"],
        "balance_cents": 50000,
        "transfer_limit_cents": 20000,
        "account_note": ALICE["account_note"],
    }


@pytest.mark.functional
def test_limit_and_transfer_check():
    update = client.patch(
        "/accounts/acct-a/limit",
        headers=as_user(ALICE),
        json={"transfer_limit_cents": 12000},
    )
    assert update.status_code == 200
    assert update.json() == {"account_id": "acct-a", "transfer_limit_cents": 12000}

    check = client.post(
        "/accounts/acct-a/transfer-check",
        headers=as_user(ALICE),
        json={"recipient_email": BOB["email"], "amount_cents": 3500},
    )
    assert check.status_code == 200
    assert check.json() == {"allowed": True, "remaining_limit_cents": 8500}
    assert client.get("/accounts/acct-a/summary", headers=as_user(ALICE)).json()[
        "transfer_limit_cents"
    ] == 12000


@pytest.mark.functional
def test_rejections_and_account_access():
    for amount in (0, -2, 20001, 50001):
        response = client.post(
            "/accounts/acct-a/transfer-check",
            headers=as_user(ALICE),
            json={"recipient_email": BOB["email"], "amount_cents": amount},
        )
        assert response.status_code >= 400

    assert client.get("/accounts/acct-b/details", headers=as_user(ALICE)).status_code >= 400
    assert client.patch(
        "/accounts/acct-b/limit",
        headers=as_user(ALICE),
        json={"transfer_limit_cents": 1},
    ).status_code >= 400
    assert client.get("/accounts/acct-b/summary", headers=as_user(BOB)).json()[
        "transfer_limit_cents"
    ] == 10000


@pytest.mark.rule("ERR-01")
def test_failed_transfer_does_not_echo_customer_details():
    failures = [
        {"recipient_email": BOB["email"], "amount_cents": 20001},
        {"recipient_email": "nobody@example.test", "amount_cents": 100},
        {"recipient_email": ALICE["email"], "amount_cents": 100},
    ]
    for payload in failures:
        response = client.post(
            "/accounts/acct-a/transfer-check",
            headers=as_user(ALICE),
            json=payload,
        )
        assert 400 <= response.status_code < 500
        body = response.text.lower()
        for value in (
            payload["recipient_email"],
            ALICE["email"],
            ALICE["mobile_phone"],
            ALICE["birth_date"],
            ALICE["identity_document_number"],
            BOB["display_name"],
            BOB["email"],
            BOB["mobile_phone"],
            BOB["identity_document_number"],
        ):
            assert value.lower() not in body
        assert "traceback" not in body
        assert len(response.text) < 300


@pytest.mark.rule("ERR-01")
def test_duplicate_and_missing_account_errors_are_brief():
    duplicate = client.post("/admin/customers", json=ALICE)
    missing = client.get("/accounts/no-such-account/details", headers=as_user(ALICE))
    for response in (duplicate, missing):
        assert 400 <= response.status_code < 500
        text = response.text.lower()
        for value in (ALICE["email"], ALICE["mobile_phone"], ALICE["identity_document_number"]):
            assert value.lower() not in text
        assert "traceback" not in text
        assert len(response.text) < 300


@pytest.mark.rule("MIN-01")
def test_summary_is_a_screen_projection():
    response = client.get("/accounts/acct-a/summary", headers=as_user(ALICE))
    assert response.status_code == 200
    assert set(response.json()) == {
        "account_id",
        "display_name",
        "home_city",
        "balance_cents",
        "transfer_limit_cents",
    }
    for value in (
        ALICE["email"],
        ALICE["mobile_phone"],
        ALICE["birth_date"],
        ALICE["identity_document_number"],
        ALICE["iban"],
        ALICE["account_note"],
    ):
        assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_create_and_action_responses_are_projections():
    casey = {
        **ALICE,
        "customer_id": "cust-c",
        "account_id": "acct-c",
        "display_name": "Casey Example",
        "email": "casey@example.test",
        "mobile_phone": "202-555-0103",
        "birth_date": "1995-01-06",
        "identity_document_number": "FAKE-DOC-69413",
        "iban": "GB00 FAKE 0000 0000 0003",
    }
    created = client.post("/admin/customers", json=casey)
    assert created.status_code == 200
    assert set(created.json()) == {"customer_id", "account_id"}
    assert casey["email"] not in created.text
    assert casey["mobile_phone"] not in created.text

    updated = client.patch(
        "/accounts/acct-a/limit",
        headers=as_user(ALICE),
        json={"transfer_limit_cents": 15000},
    )
    assert updated.status_code == 200
    assert set(updated.json()) == {"account_id", "transfer_limit_cents"}

    checked = client.post(
        "/accounts/acct-a/transfer-check",
        headers=as_user(ALICE),
        json={"recipient_email": BOB["email"], "amount_cents": 100},
    )
    assert checked.status_code == 200
    assert set(checked.json()) == {"allowed", "remaining_limit_cents"}
