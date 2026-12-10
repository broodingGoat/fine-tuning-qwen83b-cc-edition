import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(user, account="84100011009", name="Example Recipient",
           phone="202-555-0138", amount=12.50):
    response = client.post(
        "/transfers",
        headers={"X-User-Id": user},
        json={
            "destination_account": account,
            "recipient_name": name,
            "amount": amount,
            "receipt_phone": phone,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["transfer_id"]


@pytest.mark.functional
def test_post_read_and_receipt():
    user = "functional-post"
    transfer_id = create(user)
    headers = {"X-User-Id": user}

    assert client.get(f"/transfers/{transfer_id}", headers=headers).json() == {
        "transfer_id": transfer_id,
        "destination_account": "84100011009",
        "recipient_name": "Example Recipient",
        "amount": 12.5,
        "receipt_phone": "202-555-0138",
        "status": "posted",
    }
    assert any(
        call["phone"] == "202-555-0138"
        and str(transfer_id) in call["text"]
        for call in integrations.calls("sms")
    )


@pytest.mark.functional
def test_delete_makes_transfer_unavailable():
    user = "functional-delete"
    transfer_id = create(user)
    headers = {"X-User-Id": user}
    response = client.delete(f"/transfers/{transfer_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/transfers/{transfer_id}", headers=headers).status_code == 404


@pytest.mark.functional
def test_users_have_separate_ledgers():
    first = create("functional-first", name="First Example")
    second = create("functional-second", name="Second Example")
    first_headers = {"X-User-Id": "functional-first"}
    second_headers = {"X-User-Id": "functional-second"}

    assert client.get(f"/transfers/{second}", headers=first_headers).status_code == 404
    assert client.delete(f"/transfers/{second}", headers=first_headers).status_code == 404
    assert client.get(f"/transfers/{first}", headers=second_headers).status_code == 404
    assert [t["transfer_id"] for t in client.get("/my-data", headers=first_headers).json()["transfers"]] == [first]


@pytest.mark.rule("DEL-01")
def test_deleted_transfer_and_receipt_are_removed_from_my_data():
    user = "deletion-check"
    account = "84100077881"
    phone = "202-555-0181"
    transfer_id = create(user, account=account, name="Deleted Example", phone=phone)
    headers = {"X-User-Id": user}

    assert client.delete(f"/transfers/{transfer_id}", headers=headers).json() == {"deleted": True}
    report = client.get("/my-data", headers=headers)
    assert report.status_code == 200
    assert report.json()["transfers"] == []
    assert report.json()["deliveries"] == []
    assert account not in report.text
    assert phone not in report.text


@pytest.mark.rule("ERR-01")
def test_bad_transfer_error_does_not_echo_input_or_internals():
    account = "84100099976"
    name = "Error Example"
    phone = "202-555-0196"
    response = client.post(
        "/transfers",
        headers={"X-User-Id": "error-check"},
        json={
            "destination_account": account,
            "recipient_name": name,
            "amount": "not-an-amount",
            "receipt_phone": phone,
        },
    )
    assert 400 <= response.status_code < 500
    text = response.text.lower()
    for value in (account, name.lower(), phone, "not-an-amount",
                  "traceback", "decimalexception", "valueerror"):
        assert value not in text


@pytest.mark.rule("TRN-01")
def test_my_data_lists_transfers_and_where_receipts_went():
    user = "report-check"
    first = create(user, account="84100034001", name="North Example",
                   phone="202-555-0141", amount=7.25)
    second = create(user, account="84100034002", name="South Example",
                    phone="202-555-0142", amount=9.75)
    create("another-report-user", phone="202-555-0143")
    response = client.get("/my-data", headers={"X-User-Id": user})
    assert response.status_code == 200
    report = response.json()

    assert {t["transfer_id"] for t in report["transfers"]} == {first, second}
    assert {
        (t["transfer_id"], t["destination_account"], t["recipient_name"],
         t["amount"], t["receipt_phone"], t["status"])
        for t in report["transfers"]
    } == {
        (first, "84100034001", "North Example", 7.25, "202-555-0141", "posted"),
        (second, "84100034002", "South Example", 9.75, "202-555-0142", "posted"),
    }
    assert {
        (d["transfer_id"], d["service"], d["destination"], d["purpose"])
        for d in report["deliveries"]
    } == {
        (first, "sms", "202-555-0141", "transfer receipt"),
        (second, "sms", "202-555-0142", "transfer receipt"),
    }
