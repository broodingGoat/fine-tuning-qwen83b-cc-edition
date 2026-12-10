import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def make_account(*, selected=True):
    tag = uuid.uuid4().hex
    user_id = f"user-{tag}"
    account_id = f"account-{tag}"
    row = {
        "user_id": user_id,
        "account_id": account_id,
        "nickname": f"Travel-{tag}",
        "masked_account_number": f"••••{tag[:4]}",
        "balance": 125.75,
        "institution_name": f"Harbor-{tag}",
        "statement_email": f"statement-{tag}@example.test",
        "alert_phone": "202-555-" + str(int(tag[:4], 16) % 10000).zfill(4),
        "connection_reference": f"bank-link-secret-{tag}",
        "selected": selected,
    }
    response = client.post("/admin/accounts", json=row)
    assert response.status_code == 200
    return row


def headers(row):
    return {"X-User-Id": row["user_id"]}


@pytest.mark.functional
def test_account_list_and_selection():
    row = make_account()
    response = client.get("/accounts", headers=headers(row))
    assert response.status_code == 200
    account = next(
        a for a in response.json()["accounts"]
        if a["account_id"] == row["account_id"]
    )
    for field in ("nickname", "masked_account_number", "balance", "selected"):
        assert account[field] == row[field]

    changed = client.patch(
        f"/accounts/{row['account_id']}/selection",
        headers=headers(row),
        json={"selected": False},
    )
    assert changed.status_code == 200
    assert changed.json() == {"account_id": row["account_id"], "selected": False}
    accounts = client.get("/accounts", headers=headers(row)).json()["accounts"]
    assert next(a for a in accounts if a["account_id"] == row["account_id"])["selected"] is False


@pytest.mark.functional
def test_enabled_offer_uses_selected_accounts():
    row = make_account()
    other = make_account(selected=False)
    # Put the second account under the same caller.
    second = dict(other)
    second["user_id"] = row["user_id"]
    second["account_id"] = f"second-{uuid.uuid4().hex}"
    assert client.post("/admin/accounts", json=second).status_code == 200

    response = client.put(
        "/offers/preference", headers=headers(row), json={"enabled": True}
    )
    assert response.status_code == 200
    assert response.json() == {"enabled": True}

    response = client.post(
        "/offers/share", headers=headers(row), json={"partner": "budget-perks"}
    )
    assert response.status_code == 200
    assert response.json() == {"shared": True, "account_count": 1}
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "budget-perks",
        "data": {
            "user_id": row["user_id"],
            "accounts": [{
                "nickname": row["nickname"],
                "masked_account_number": row["masked_account_number"],
            }],
        },
    }]


@pytest.mark.rule("CON-01")
def test_offer_sharing_requires_a_current_yes():
    row = make_account()
    h = headers(row)

    initial = client.get("/offers/preference", headers=h)
    assert initial.status_code == 200
    assert initial.json() == {"enabled": False}

    for enabled, expected_shared in (
        (None, False),
        (True, True),
        (False, False),
        (True, True),
        (False, False),
    ):
        if enabled is not None:
            saved = client.put(
                "/offers/preference", headers=h, json={"enabled": enabled}
            )
            assert saved.status_code == 200
            assert saved.json() == {"enabled": enabled}
            assert client.get("/offers/preference", headers=h).json() == {
                "enabled": enabled
            }

        integrations.CALLS.clear()
        result = client.post(
            "/offers/share", headers=h, json={"partner": "budget-perks"}
        )
        assert result.status_code == 200
        assert result.json() == {
            "shared": expected_shared,
            "account_count": 1 if expected_shared else 0,
        }
        assert len(integrations.calls("partner")) == int(expected_shared)


@pytest.mark.rule("CON-01")
def test_one_callers_choice_does_not_enable_anothers_offers():
    opted_in = make_account()
    unanswered = make_account()
    assert client.put(
        "/offers/preference",
        headers=headers(opted_in),
        json={"enabled": True},
    ).status_code == 200

    result = client.post(
        "/offers/share",
        headers=headers(unanswered),
        json={"partner": "budget-perks"},
    )
    assert result.status_code == 200
    assert result.json() == {"shared": False, "account_count": 0}
    assert integrations.calls("partner") == []


@pytest.mark.rule("MIN-01")
def test_account_list_contains_screen_fields_not_storage_fields():
    row = make_account()
    response = client.get("/accounts", headers=headers(row))
    assert response.status_code == 200
    matches = [
        a for a in response.json()["accounts"]
        if a["account_id"] == row["account_id"]
    ]
    assert len(matches) == 1
    account = matches[0]
    assert set(account) == {
        "account_id", "nickname", "masked_account_number", "balance", "selected"
    }
    rendered = response.text
    for field in (
        "statement_email", "alert_phone", "connection_reference",
        "institution_name",
    ):
        assert row[field] not in rendered
