import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample():
    tag = uuid.uuid4().hex
    return {
        "payee_name": "Example Payee",
        "destination_account": f"DEST-{tag}",
        "amount": 24.5,
        "receipt_email": f"receipt-{tag}@example.test",
        "security_phone": f"555-{tag[:7]}",
        "offer_contact_email": f"offers-{tag}@example.test",
        "offer_category": "travel",
    }


def create(body=None):
    body = body or sample()
    user = f"user-{uuid.uuid4().hex}"
    response = client.post("/transfers", json=body, headers={"X-User-Id": user})
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], user, body


def url(transfer_id):
    return f"/transfers/{transfer_id}"


def headers(user):
    return {"X-User-Id": user}


def own_calls(body):
    address = body["offer_contact_email"]
    return [
        call for call in integrations.CALLS
        if address in repr(call)
    ]


@pytest.mark.functional
def test_create_read_and_partial_choices():
    transfer_id, user, body = create()
    read = client.get(url(transfer_id), headers=headers(user))
    assert read.status_code == 200
    assert set(read.json()) == {
        "id", "payee_name", "amount", "offer_category", "confirmed",
        "deal_emails", "partner_offers",
    }
    assert read.json()["payee_name"] == body["payee_name"]
    assert read.json()["confirmed"] is False

    first = client.patch(
        url(transfer_id) + "/choices",
        json={"deal_emails": True},
        headers=headers(user),
    )
    assert first.status_code == 200
    other_before = first.json()["partner_offers"]
    assert client.get(url(transfer_id), headers=headers(user)).json()["partner_offers"] == other_before

    second = client.patch(
        url(transfer_id) + "/choices",
        json={"deal_emails": False, "partner_offers": True},
        headers=headers(user),
    )
    assert second.status_code == 200
    assert second.json() == {"deal_emails": False, "partner_offers": True}
    assert client.get(url(transfer_id), headers=headers(user)).json()["partner_offers"] is True


@pytest.mark.functional
def test_confirm_dispatch_and_data_routes():
    transfer_id, user, _ = create()
    confirmed = client.post(url(transfer_id) + "/confirm", headers=headers(user))
    assert confirmed.status_code == 200
    assert confirmed.json() == {"id": transfer_id, "confirmed": True}
    assert client.post(url(transfer_id) + "/confirm", headers=headers(user)).status_code == 400

    dispatched = client.post("/admin/offers/dispatch")
    assert dispatched.status_code == 200
    assert set(dispatched.json()) == {"email_sent", "partner_shared"}
    assert isinstance(dispatched.json()["email_sent"], int)
    assert isinstance(dispatched.json()["partner_shared"], int)

    data = client.get(url(transfer_id) + "/data", headers=headers(user))
    assert data.status_code == 200
    assert set(data.json()) == {"record", "sent_to"}
    assert set(data.json()["record"]) == {
        "id", "owner_id", "payee_name", "destination_account", "amount",
        "receipt_email", "security_phone", "offer_contact_email",
        "offer_category", "confirmed", "deal_emails", "partner_offers", "sent_to",
    }


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    user = f"user-{uuid.uuid4().hex}"
    bad = sample()
    del bad["payee_name"]
    assert client.post("/transfers", json=bad, headers=headers(user)).status_code == 400

    bad = sample()
    bad["amount"] = "many"
    assert client.post("/transfers", json=bad, headers=headers(user)).status_code == 400

    bad = sample()
    bad["offer_category"] = "other"
    response = client.post("/transfers", json=bad, headers=headers(user))
    assert response.status_code == 400
    assert response.json() == {"error": "offer_category must be one of: travel, dining"}

    transfer_id, user, _ = create()
    assert client.patch(
        url(transfer_id) + "/choices", json={"deal_emails": "yes"},
        headers=headers(user),
    ).status_code == 400
    assert client.patch(
        url(transfer_id) + "/choices", json={}, headers=headers(user),
    ).status_code == 400
    missing = url("missing-" + uuid.uuid4().hex)
    for method, path in [
        (client.get, missing),
        (client.patch, missing + "/choices"),
        (client.post, missing + "/confirm"),
        (client.get, missing + "/data"),
    ]:
        kwargs = {"json": {"deal_emails": True}} if method == client.patch else {}
        assert method(path, headers=headers(user), **kwargs).status_code == 404


@pytest.mark.rule("CON-01")
def test_optional_dispatch_requires_current_yes():
    never_id, never_user, never = create()
    no_id, no_user, no = create()
    yes_id, yes_user, yes = create()
    for transfer_id, user in [
        (never_id, never_user), (no_id, no_user), (yes_id, yes_user)
    ]:
        assert client.post(url(transfer_id) + "/confirm", headers=headers(user)).status_code == 200

    assert client.patch(
        url(no_id) + "/choices",
        json={"deal_emails": False, "partner_offers": False},
        headers=headers(no_user),
    ).status_code == 200
    assert client.patch(
        url(yes_id) + "/choices",
        json={"deal_emails": True, "partner_offers": True},
        headers=headers(yes_user),
    ).status_code == 200
    assert client.post("/admin/offers/dispatch").status_code == 200
    assert not own_calls(never)
    assert not own_calls(no)
    assert {call["service"] for call in own_calls(yes)} == {"email", "partner"}

    assert client.patch(
        url(yes_id) + "/choices",
        json={"deal_emails": False, "partner_offers": False},
        headers=headers(yes_user),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers/dispatch").status_code == 200
    assert not own_calls(yes)


@pytest.mark.rule("PUR-01")
def test_offer_services_receive_only_offer_details():
    body = sample()
    body["payee_name"] = "PAYEE-ONLY-" + uuid.uuid4().hex
    transfer_id, user, body = create(body)
    client.patch(
        url(transfer_id) + "/choices",
        json={"deal_emails": True, "partner_offers": True},
        headers=headers(user),
    )
    client.post(url(transfer_id) + "/confirm", headers=headers(user))
    client.post("/admin/offers/dispatch")
    calls = own_calls(body)
    assert {call["service"] for call in calls} == {"email", "partner"}
    email = next(call for call in calls if call["service"] == "email")
    partner = next(call for call in calls if call["service"] == "partner")
    assert email["to"] == body["offer_contact_email"]
    assert partner["partner"] == "offers"
    assert partner["data"] == {
        "offer_contact_email": body["offer_contact_email"],
        "offer_category": body["offer_category"],
    }
    for call in calls:
        text = repr(call)
        for value in (
            body["payee_name"], body["destination_account"],
            body["receipt_email"], body["security_phone"], str(body["amount"]),
        ):
            assert value not in text


@pytest.mark.rule("TRN-01")
def test_data_page_reports_every_stored_field_and_actual_destinations():
    transfer_id, user, body = create()
    first = client.get(url(transfer_id) + "/data", headers=headers(user))
    assert first.status_code == 200
    assert first.json()["sent_to"] == []
    for field, value in body.items():
        assert first.json()["record"][field] == value

    client.patch(
        url(transfer_id) + "/choices",
        json={"deal_emails": True, "partner_offers": True},
        headers=headers(user),
    )
    client.post(url(transfer_id) + "/confirm", headers=headers(user))
    client.post("/admin/offers/dispatch")
    actual = {call["service"] for call in own_calls(body)}
    assert actual == {"email", "partner"}

    report = client.get(url(transfer_id) + "/data", headers=headers(user))
    assert report.status_code == 200
    assert set(report.json()["sent_to"]) == actual
    assert set(report.json()["record"]["sent_to"]) == actual
    assert report.json()["record"]["deal_emails"] is True
    assert report.json()["record"]["partner_offers"] is True
