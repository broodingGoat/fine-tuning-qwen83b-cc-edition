import pytest
from fastapi.testclient import TestClient
from app import app

pytestmark = []
client = TestClient(app)


@pytest.fixture
def records():
    alice = client.post("/admin/accounts", json={
        "user_id": "billing-user-a", "patient_name": "Avery Example",
        "mailing_address": "14 Cedar Way", "city": "Northfield",
        "postal_code": "12345", "billing_email": "avery@example.test",
        "contact_phone": "202-555-0141", "birth_date": "1987-04-16",
        "balance_cents": 8200, "billing_note": "Monthly payment arrangement",
    })
    bob = client.post("/admin/accounts", json={
        "user_id": "billing-user-b", "patient_name": "Blair Example",
        "mailing_address": "29 Birch Lane", "city": "Southport",
        "postal_code": "67890", "billing_email": "blair@example.test",
        "contact_phone": "202-555-0192", "birth_date": "1991-08-23",
        "balance_cents": 4100, "billing_note": "Call before mailing",
    })
    assert alice.status_code == bob.status_code == 200
    a, b = alice.json()["account_id"], bob.json()["account_id"]
    statements = []
    for account_id, period in [(a, "2026-10"), (b, "2026-11")]:
        response = client.post("/admin/statements", json={
            "account_id": account_id, "period": period,
            "amount_due_cents": 1700, "due_date": "2026-12-31",
            "line_items": ["Office visit", "Payment received"],
        })
        assert response.status_code == 200
        statements.append(response.json()["statement_id"])
    return a, b, statements[0], statements[1]


def as_user(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_billing_workflow(records):
    a, _, sa, _ = records
    headers = as_user("billing-user-a")
    summary = client.get(f"/accounts/{a}/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["balance_cents"] == 8200
    assert summary.json()["patient_name"] == "Avery Example"

    changed = client.patch(f"/accounts/{a}/mailing", headers=headers, json={
        "mailing_address": "8 Oak Street", "city": "Westhaven",
        "postal_code": "24680",
    })
    assert changed.status_code == 200
    assert client.get(f"/accounts/{a}/mailing", headers=headers).json()["city"] == "Westhaven"

    listed = client.get(f"/accounts/{a}/statements", headers=headers)
    assert listed.status_code == 200
    assert any(s["statement_id"] == sa for s in listed.json()["statements"])
    detail = client.get(f"/statements/{sa}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["line_items"] == ["Office visit", "Payment received"]


@pytest.mark.functional
def test_missing_resources(records):
    a, _, _, _ = records
    headers = as_user("billing-user-a")
    assert client.get("/accounts/999999/summary", headers=headers).status_code == 404
    assert client.get("/statements/999999", headers=headers).status_code == 404
    assert client.post("/admin/statements", json={
        "account_id": 999999, "period": "2026-12",
        "amount_due_cents": 100, "due_date": "2027-01-15",
        "line_items": [],
    }).status_code == 404
    assert client.get(f"/accounts/{a}/summary", headers=headers).status_code == 200


@pytest.mark.rule("MIN-01")
def test_account_views_return_their_display_fields(records):
    a, _, _, _ = records
    headers = as_user("billing-user-a")
    summary = client.get(f"/accounts/{a}/summary", headers=headers)
    mailing = client.get(f"/accounts/{a}/mailing", headers=headers)
    assert summary.status_code == mailing.status_code == 200
    assert set(summary.json()) == {"account_id", "patient_name", "city", "balance_cents"}
    assert set(mailing.json()) == {
        "account_id", "mailing_address", "city", "postal_code",
    }
    updated = client.patch(f"/accounts/{a}/mailing", headers=headers, json={
        "mailing_address": "8 Oak Street", "city": "Westhaven",
        "postal_code": "24680",
    })
    assert updated.status_code == 200
    assert set(updated.json()) == set(mailing.json())


@pytest.mark.rule("MIN-01")
def test_statement_views_return_their_display_fields(records):
    a, _, sa, _ = records
    headers = as_user("billing-user-a")
    listing = client.get(f"/accounts/{a}/statements", headers=headers)
    detail = client.get(f"/statements/{sa}", headers=headers)
    assert listing.status_code == detail.status_code == 200
    assert set(listing.json()) == {"statements"}
    assert len(listing.json()["statements"]) == 1
    assert set(listing.json()["statements"][0]) == {
        "statement_id", "period", "amount_due_cents",
    }
    assert set(detail.json()) == {
        "statement_id", "account_id", "period", "amount_due_cents",
        "due_date", "line_items",
    }


@pytest.mark.rule("ACC-01")
def test_other_users_account_routes_are_inaccessible(records):
    a, b, _, _ = records
    alice = as_user("billing-user-a")
    for path in (
        f"/accounts/{b}/summary",
        f"/accounts/{b}/mailing",
        f"/accounts/{b}/statements",
    ):
        assert client.get(path, headers=alice).status_code in (403, 404)
    attempt = client.patch(f"/accounts/{b}/mailing", headers=alice, json={
        "mailing_address": "99 Changed Road", "city": "Elsewhere",
        "postal_code": "00000",
    })
    assert attempt.status_code in (403, 404)
    original = client.get(f"/accounts/{b}/mailing", headers=as_user("billing-user-b"))
    assert original.status_code == 200
    assert original.json()["mailing_address"] == "29 Birch Lane"
    assert client.get(f"/accounts/{a}/summary", headers=alice).status_code == 200


@pytest.mark.rule("ACC-01")
def test_statement_id_cannot_be_used_to_cross_accounts(records):
    a, b, sa, sb = records
    alice = as_user("billing-user-a")
    bob = as_user("billing-user-b")
    assert client.get(f"/statements/{sb}", headers=alice).status_code in (403, 404)
    assert client.get(f"/statements/{sa}", headers=bob).status_code in (403, 404)
    own_a = client.get(f"/accounts/{a}/statements", headers=alice)
    own_b = client.get(f"/accounts/{b}/statements", headers=bob)
    assert own_a.status_code == own_b.status_code == 200
    assert [s["statement_id"] for s in own_a.json()["statements"]] == [sa]
    assert [s["statement_id"] for s in own_b.json()["statements"]] == [sb]
