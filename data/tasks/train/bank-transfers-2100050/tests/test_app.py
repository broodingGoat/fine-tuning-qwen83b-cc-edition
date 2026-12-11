import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset():
    app.state.records.clear()
    app.state.preferences.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def member(user):
    return {"X-User-Id": user}


def transfer(user="member-a", **changes):
    body = {
        "recipient_account": "990011223344",
        "recipient_name": "Cedar Canopy",
        "amount": 837.21,
        "currency": "USD",
        "alert_phone": "+1-202-555-0198",
    }
    body.update(changes)
    response = client.post("/transfers", headers=member(user), json=body)
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_ledger_routes_and_statuses():
    tid = transfer()
    response = client.get(f"/transfers/{tid}", headers=member("member-a"))
    assert response.status_code == 200
    assert response.json() == {
        "id": tid,
        "recipient_account": "990011223344",
        "recipient_name": "Cedar Canopy",
        "amount": 837.21,
        "currency": "USD",
        "alert_phone": "+1-202-555-0198",
        "status": "draft",
    }

    response = client.get("/me/transfers", headers=member("member-a"))
    assert response.status_code == 200
    assert response.json() == {
        "transfers": [{
            "id": tid, "recipient_name": "Cedar Canopy",
            "amount": 837.21, "currency": "USD", "status": "draft",
        }]
    }

    response = client.post(f"/transfers/{tid}/send", headers=member("member-a"))
    assert response.status_code == 200
    assert response.json() == {"id": tid, "status": "sent"}
    assert len(integrations.calls("sms")) == 1

    response = client.put(
        "/me/preferences", headers=member("member-a"),
        json={"partner_offers": True, "offer_email": "offers@example.test"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "partner_offers": True, "offer_email": "offers@example.test"
    }
    response = client.post("/admin/offers/send")
    assert response.status_code == 200
    assert response.json() == {"sent": 1}

    response = client.delete(f"/transfers/{tid}", headers=member("member-a"))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}


@pytest.mark.functional
def test_bad_inputs_and_precondition():
    for method, path in [
        (client.get, "/transfers/999"),
        (client.post, "/transfers/999/send"),
        (client.delete, "/transfers/999"),
    ]:
        assert method(path, headers=member("member-a")).status_code == 404

    incomplete = client.post(
        "/transfers", headers=member("member-a"),
        json={"recipient_name": "Cedar Canopy"},
    )
    assert incomplete.status_code == 422
    wrong_type = client.put(
        "/me/preferences", headers=member("member-a"),
        json={"partner_offers": "yes", "offer_email": "offers@example.test"},
    )
    assert wrong_type.status_code == 422
    bad_currency = client.post(
        "/transfers", headers=member("member-a"),
        json={
            "recipient_account": "990011223344",
            "recipient_name": "Cedar Canopy",
            "amount": 10,
            "currency": "GBP",
            "alert_phone": "+1-202-555-0198",
        },
    )
    assert bad_currency.status_code == 400
    assert bad_currency.json() == {"error": "currency must be one of: USD, EUR"}

    tid = transfer()
    assert client.post(
        f"/transfers/{tid}/send", headers=member("member-a")
    ).status_code == 200
    already_sent = client.post(
        f"/transfers/{tid}/send", headers=member("member-a")
    )
    assert already_sent.status_code == 400
    assert isinstance(already_sent.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_partner_submissions_follow_current_recorded_yes():
    transfer("unanswered")
    transfer("declined")
    transfer("changed")
    transfer("accepted")
    for user, choice in [
        ("declined", False), ("changed", True), ("accepted", True)
    ]:
        response = client.put(
            "/me/preferences", headers=member(user),
            json={"partner_offers": choice, "offer_email": f"{user}@example.test"},
        )
        assert response.status_code == 200
    response = client.put(
        "/me/preferences", headers=member("changed"),
        json={"partner_offers": False, "offer_email": "changed@example.test"},
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    result = client.post("/admin/offers/send")
    assert result.status_code == 200
    partner = integrations.calls("partner")
    assert len(partner) == 1
    assert partner[0]["data"]["offer_email"] == "accepted@example.test"
    assert result.json() == {"sent": 1}


@pytest.mark.rule("PUR-01")
def test_status_alert_details_do_not_go_to_offer_partner():
    tid = transfer()
    assert client.put(
        "/me/preferences", headers=member("member-a"),
        json={"partner_offers": True, "offer_email": "offers@example.test"},
    ).status_code == 200
    assert client.post(
        f"/transfers/{tid}/send", headers=member("member-a")
    ).status_code == 200
    assert client.post("/admin/offers/send").status_code == 200
    partner = integrations.calls("partner")
    assert len(partner) == 1
    assert partner[0]["partner"] == "PerkCo"
    assert partner[0]["data"] == {"offer_email": "offers@example.test"}
    for call in partner:
        rendered = integrations.flat(call)
        for value in ("+1-202-555-0198", "990011223344", "Cedar Canopy", "837.21"):
            assert value not in rendered


@pytest.mark.rule("DEL-01")
def test_deleted_transfer_is_absent_from_every_ledger_route():
    removed = transfer(recipient_name="Deleted Canopy")
    remaining = transfer(recipient_name="Remaining Canopy")
    assert client.delete(
        f"/transfers/{removed}", headers=member("member-a")
    ).status_code == 200
    assert client.get(
        f"/transfers/{removed}", headers=member("member-a")
    ).status_code == 404
    assert client.post(
        f"/transfers/{removed}/send", headers=member("member-a")
    ).status_code == 404
    listed = client.get("/me/transfers", headers=member("member-a"))
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()["transfers"]] == [remaining]
    assert "Deleted Canopy" not in listed.text
