import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def account():
    token = uuid.uuid4().hex
    holder = "holder-" + token
    recipient = "recipient-" + token
    address = "12 Example Lane " + token
    response = client.post(
        "/admin/accounts",
        json={
            "holder_user_id": holder,
            "holder_name": "Example Holder",
            "service_address": address,
            "usage_kwh": 314,
            "billing_email": token + "@example.test",
        },
    )
    assert response.status_code == 200
    return response.json()["account_id"], holder, recipient, address


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_routes_and_success_codes():
    aid, holder, recipient, address = account()
    assert client.get(f"/accounts/{aid}/offer-choice", headers=headers(holder)).json() == {
        "choice": "unset"
    }

    created = client.post(
        f"/accounts/{aid}/shares",
        headers=headers(holder),
        json={"recipient_user_id": recipient, "scope": "address"},
    )
    assert created.status_code == 200
    sid = created.json()["share_id"]

    opened = client.get(f"/shares/{sid}", headers=headers(recipient))
    assert opened.status_code == 200
    assert opened.json() == {
        "share_id": sid,
        "account_id": aid,
        "scope": "address",
        "value": address,
    }

    listing = client.get("/admin/shares")
    assert listing.status_code == 200
    assert {
        "share_id": sid,
        "account_id": aid,
        "recipient_user_id": recipient,
        "scope": "address",
    } in listing.json()["shares"]

    changed = client.put(
        f"/accounts/{aid}/offer-choice",
        headers=headers(holder),
        json={"choice": "yes"},
    )
    assert changed.status_code == 200
    assert changed.json() == {"choice": "yes"}
    checked = client.get(f"/accounts/{aid}/offer-choice", headers=headers(holder))
    assert checked.status_code == 200
    assert checked.json() == {"choice": "yes"}

    offered = client.post(f"/admin/offers/{aid}")
    assert offered.status_code == 200
    assert offered.json() == {"sent": True}
    assert integrations.calls("partner")[-1] == {
        "service": "partner",
        "partner": "energy_saver",
        "data": {"service_address": address, "usage_kwh": 314},
    }

    removed = client.delete(f"/shares/{sid}", headers=headers(holder))
    assert removed.status_code == 204
    assert removed.content == b""


@pytest.mark.functional
def test_bad_inputs_precondition_and_unknown_ids():
    aid, holder, recipient, _ = account()
    missing = 987654321

    assert client.post("/admin/accounts", json={"holder_user_id": holder}).status_code == 400
    assert client.post(
        "/admin/accounts",
        json={
            "holder_user_id": holder,
            "holder_name": "Example",
            "service_address": "1 Example Road",
            "usage_kwh": "not an integer",
            "billing_email": "bill@example.test",
        },
    ).status_code == 400

    assert client.post(
        f"/accounts/{aid}/shares",
        headers=headers(holder),
        json={"recipient_user_id": recipient},
    ).status_code == 400
    assert client.post(
        f"/accounts/{aid}/shares",
        headers=headers(holder),
        json={"recipient_user_id": recipient, "scope": "both"},
    ).status_code == 400
    assert client.post(
        f"/accounts/{aid}/shares",
        headers=headers(holder),
        json={"recipient_user_id": holder, "scope": "usage"},
    ).status_code == 400

    assert client.put(
        f"/accounts/{aid}/offer-choice", headers=headers(holder), json={}
    ).status_code == 400
    assert client.put(
        f"/accounts/{aid}/offer-choice",
        headers=headers(holder),
        json={"choice": "maybe"},
    ).status_code == 400

    assert client.post(
        f"/accounts/{missing}/shares",
        headers=headers(holder),
        json={"recipient_user_id": recipient, "scope": "usage"},
    ).status_code == 404
    assert client.get(f"/shares/{missing}", headers=headers(recipient)).status_code == 404
    assert client.delete(f"/shares/{missing}", headers=headers(holder)).status_code == 404
    assert client.get(
        f"/accounts/{missing}/offer-choice", headers=headers(holder)
    ).status_code == 404
    assert client.put(
        f"/accounts/{missing}/offer-choice",
        headers=headers(holder),
        json={"choice": "yes"},
    ).status_code == 404
    assert client.post(f"/admin/offers/{missing}").status_code == 404


@pytest.mark.rule("CON-01")
def test_offer_choice_defaults_to_no_handoff_and_withdrawal_is_immediate():
    aid, holder, _, address = account()

    assert client.get(
        f"/accounts/{aid}/offer-choice", headers=headers(holder)
    ).json() == {"choice": "unset"}
    assert client.post(f"/admin/offers/{aid}").json() == {"sent": False}
    assert integrations.calls("partner") == []

    assert client.put(
        f"/accounts/{aid}/offer-choice",
        headers=headers(holder),
        json={"choice": "yes"},
    ).status_code == 200
    assert client.post(f"/admin/offers/{aid}").json() == {"sent": True}
    assert any(
        c["data"].get("service_address") == address
        for c in integrations.calls("partner")
    )

    integrations.CALLS.clear()
    assert client.put(
        f"/accounts/{aid}/offer-choice",
        headers=headers(holder),
        json={"choice": "no"},
    ).status_code == 200
    assert client.get(
        f"/accounts/{aid}/offer-choice", headers=headers(holder)
    ).json() == {"choice": "no"}
    assert client.post(f"/admin/offers/{aid}").json() == {"sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("DEL-01")
def test_removed_share_is_absent_from_current_shares():
    aid, holder, recipient, _ = account()
    made = client.post(
        f"/accounts/{aid}/shares",
        headers=headers(holder),
        json={"recipient_user_id": recipient, "scope": "usage"},
    )
    assert made.status_code == 200
    sid = made.json()["share_id"]
    assert client.get(f"/shares/{sid}", headers=headers(recipient)).status_code == 200

    assert client.delete(f"/shares/{sid}", headers=headers(holder)).status_code == 204
    assert client.get(f"/shares/{sid}", headers=headers(recipient)).status_code == 404

    listing = client.get("/admin/shares")
    assert listing.status_code == 200
    assert all(row["share_id"] != sid for row in listing.json()["shares"])
