import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def dispute(user, tag):
    response = client.post(
        "/admin/disputes",
        json={
            "user_id": user,
            "cardholder_name": f"Cardholder {tag}",
            "card_number": f"411111111111{tag:0>4}",
            "transactions": [
                {
                    "transaction_id": f"txn-{tag}",
                    "merchant": f"Merchant {tag}",
                    "amount": 42.5,
                    "reason": f"Unrecognized purchase {tag}",
                }
            ],
        },
    )
    assert response.status_code == 200
    return response.json()["dispute_id"]


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_bulk_export_and_saved_export():
    user = "bulk-user"
    first = dispute(user, "8101")
    second = dispute(user, "8102")
    other = dispute("another-user", "8103")

    made = client.post("/exports", headers=headers(user), json={"delivery": "download"})
    assert made.status_code == 200
    body = made.json()
    assert set(body) == {"export_id", "disputes"}
    assert {row["dispute_id"] for row in body["disputes"]} == {first, second}
    assert other not in {row["dispute_id"] for row in body["disputes"]}
    assert all(
        set(row) == {"dispute_id", "cardholder_name", "card_number", "transactions"}
        for row in body["disputes"]
    )
    assert client.get(
        f"/exports/{body['export_id']}", headers=headers(user)
    ).json() == body
    assert integrations.calls("partner") == []


@pytest.mark.functional
def test_enabled_partner_delivery():
    user = "partner-user"
    dispute(user, "8201")
    changed = client.put(
        "/preferences", headers=headers(user), json={"partner_export": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"partner_export": True}

    made = client.post("/exports", headers=headers(user), json={"delivery": "partner"})
    assert made.status_code == 200
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "dispute_processor",
        "data": made.json(),
    }]


@pytest.mark.rule("CON-01")
def test_no_answer_is_not_partner_permission():
    user = "choice-unset"
    dispute(user, "8301")
    assert client.get("/preferences", headers=headers(user)).json() == {
        "partner_export": False
    }
    response = client.post(
        "/exports", headers=headers(user), json={"delivery": "partner"}
    )
    assert response.status_code == 403
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_bulk_export():
    user = "choice-withdrawn"
    dispute(user, "8302")
    assert client.put(
        "/preferences", headers=headers(user), json={"partner_export": True}
    ).status_code == 200
    assert client.post(
        "/exports", headers=headers(user), json={"delivery": "partner"}
    ).status_code == 200

    assert client.put(
        "/preferences", headers=headers(user), json={"partner_export": False}
    ).json() == {"partner_export": False}
    assert client.get("/preferences", headers=headers(user)).json() == {
        "partner_export": False
    }
    integrations.CALLS.clear()
    response = client.post(
        "/exports", headers=headers(user), json={"delivery": "partner"}
    )
    assert response.status_code == 403
    assert integrations.calls("partner") == []


@pytest.mark.rule("DEL-01")
def test_deletion_removes_dispute_from_saved_and_new_bulk_exports():
    user = "deletion-user"
    removed = dispute(user, "8401")
    retained = dispute(user, "8402")
    original = client.post(
        "/exports", headers=headers(user), json={"delivery": "download"}
    ).json()
    assert {d["dispute_id"] for d in original["disputes"]} == {removed, retained}

    response = client.delete(f"/disputes/{removed}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    saved = client.get(
        f"/exports/{original['export_id']}", headers=headers(user)
    )
    assert saved.status_code == 200
    assert {d["dispute_id"] for d in saved.json()["disputes"]} == {retained}
    assert "8401" not in saved.text

    current = client.post(
        "/exports", headers=headers(user), json={"delivery": "download"}
    )
    assert {d["dispute_id"] for d in current.json()["disputes"]} == {retained}
    admin = client.get("/admin/disputes")
    assert admin.status_code == 200
    assert removed not in {d["dispute_id"] for d in admin.json()["disputes"]}
    assert "8401" not in admin.text
