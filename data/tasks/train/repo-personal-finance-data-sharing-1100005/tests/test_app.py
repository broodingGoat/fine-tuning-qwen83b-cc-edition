import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
ALICE = {"X-User-Id": "alice"}
BOB = {"X-User-Id": "bob"}


@pytest.fixture(autouse=True)
def clean():
    integrations.CALLS.clear()
    assert client.post("/admin/reset", json={}).json() == {"cleared": True}


def seed(user, account):
    payload = {
        "user_id": user,
        "display_name": f"{user} Example",
        "city": "Portland" if user == "alice" else "Salem",
        "contact_email": f"{user}@example.test",
        "mobile_phone": "202-555-0101" if user == "alice" else "202-555-0102",
        "date_of_birth": "1991-04-06",
        "accounts": [{
            "account_id": account,
            "nickname": f"{user} everyday",
            "institution": "Example Credit",
            "balance": 1250,
            "routing_reference": f"ROUTE-{user}-731",
            "payroll_note": f"PAYROLL-{user}-884",
        }],
    }
    assert client.post("/admin/seed", json=payload).json() == {"user_id": user}


def make_share(headers, account, note="Adviser discussion 555-0198"):
    response = client.post("/shares", headers=headers, json={
        "partner": "Budget Partner",
        "selected_account_ids": [account],
        "financial_data_permissions": ["balances", "transactions"],
        "history_months": 3,
        "advisor_note": note,
    })
    assert response.status_code == 200, response.text
    return response.json()["share_id"]


def expected_detail(share_id):
    return {
        "share_id": share_id,
        "partner": "Budget Partner",
        "selected_account_ids": ["a-checking"],
        "financial_data_permissions": ["balances", "transactions"],
        "history_months": 3,
    }


@pytest.mark.functional
def test_plan_and_offer_workflow():
    seed("alice", "a-checking")
    accounts = client.get("/accounts", headers=ALICE).json()
    assert len(accounts) == 1
    assert accounts[0]["nickname"] == "alice everyday"

    share_id = make_share(ALICE, "a-checking")
    listed = client.get("/shares", headers=ALICE).json()
    assert listed == [{"share_id": share_id, "partner": "Budget Partner"}]
    detail = client.get(f"/shares/{share_id}", headers=ALICE).json()
    for field, value in expected_detail(share_id).items():
        assert detail[field] == value

    assert client.put("/preferences", headers=ALICE, json={
        "partner_offers": True
    }).json() == {"partner_offers": True}
    assert client.post(f"/shares/{share_id}/offer", headers=ALICE, json={}).json() == {
        "sent": True
    }
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "Budget Partner",
        "data": {
            "city": "Portland",
            "account_nicknames": ["alice everyday"],
            "financial_data_permissions": ["balances", "transactions"],
            "history_months": 3,
        },
    }]


@pytest.mark.rule("ACC-01")
def test_other_customers_plan_unreachable_by_id():
    seed("alice", "a-checking")
    seed("bob", "b-checking")
    share_id = make_share(ALICE, "a-checking", "ALICE-PLAN-555-0137")
    assert client.put("/preferences", headers=BOB, json={
        "partner_offers": True
    }).status_code == 200

    response = client.get(f"/shares/{share_id}", headers=BOB)
    assert response.status_code in (403, 404)
    assert "ALICE-PLAN-555-0137" not in response.text

    response = client.post(f"/shares/{share_id}/offer", headers=BOB, json={})
    assert response.status_code in (403, 404)
    assert integrations.calls("partner") == []
    assert client.get("/shares", headers=BOB).json() == []

    foreign = client.post("/shares", headers=BOB, json={
        "partner": "Budget Partner",
        "selected_account_ids": ["a-checking"],
        "financial_data_permissions": ["balances"],
        "history_months": 1,
        "advisor_note": "Bob's note",
    })
    assert foreign.status_code in (400, 403, 404, 422)


@pytest.mark.rule("CON-01")
def test_optional_offer_needs_yes_and_stops_after_withdrawal():
    seed("alice", "a-checking")
    share_id = make_share(ALICE, "a-checking")
    assert client.get("/preferences", headers=ALICE).json() == {
        "partner_offers": False
    }
    assert client.post(f"/shares/{share_id}/offer", headers=ALICE, json={}).json() == {
        "sent": False
    }
    assert integrations.calls("partner") == []

    assert client.put("/preferences", headers=ALICE, json={
        "partner_offers": True
    }).json() == {"partner_offers": True}
    assert client.post(f"/shares/{share_id}/offer", headers=ALICE, json={}).json() == {
        "sent": True
    }
    assert len(integrations.calls("partner")) == 1

    assert client.put("/preferences", headers=ALICE, json={
        "partner_offers": False
    }).json() == {"partner_offers": False}
    assert client.get("/preferences", headers=ALICE).json() == {
        "partner_offers": False
    }
    assert client.post(f"/shares/{share_id}/offer", headers=ALICE, json={}).json() == {
        "sent": False
    }
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("MIN-01")
def test_customer_views_have_the_specified_fields():
    seed("alice", "a-checking")
    share_id = make_share(ALICE, "a-checking", "PRIVATE-ADVISER-NOTE-555-0188")
    assert client.get("/accounts", headers=ALICE).json() == [{
        "account_id": "a-checking",
        "nickname": "alice everyday",
        "institution": "Example Credit",
    }]
    assert client.get("/shares", headers=ALICE).json() == [{
        "share_id": share_id,
        "partner": "Budget Partner",
    }]
    assert client.get(f"/shares/{share_id}", headers=ALICE).json() == expected_detail(
        share_id
    )
    assert client.get("/preferences", headers=ALICE).json() == {
        "partner_offers": False
    }
