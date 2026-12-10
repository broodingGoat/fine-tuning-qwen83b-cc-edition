import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def profile(user, name="Sample Member", email="member@example.test"):
    response = client.put("/me", headers=headers(user), json={"name": name, "email": email})
    assert response.status_code == 200
    return response


@pytest.mark.functional
def test_profile_purchase_and_receipt():
    user = "basic-member-107"
    assert profile(user).json() == {"status": "saved"}
    summary = client.get("/me", headers=headers(user))
    assert summary.status_code == 200
    assert summary.json()["name"] == "Sample Member"
    assert summary.json()["points"] == 0

    response = client.post(
        "/purchases",
        headers=headers(user),
        json={"item_name": "Canvas tote", "amount_cents": 525},
    )
    assert response.status_code == 200
    purchase_id = response.json()["purchase_id"]
    assert response.json() == {"purchase_id": purchase_id, "points_earned": 5}
    assert client.get(f"/purchases/{purchase_id}", headers=headers(user)).json() == {
        "purchase_id": purchase_id,
        "item_name": "Canvas tote",
        "amount_cents": 525,
    }
    assert client.get("/me", headers=headers(user)).json()["points"] == 5
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "member@example.test",
        "subject": "Purchase receipt",
        "body": "Canvas tote: 525 cents",
    }]


@pytest.mark.functional
def test_errors_and_failed_receipt(monkeypatch):
    owner = "errors-owner-107"
    other = "errors-other-107"
    profile(owner, email="errors@example.test")
    profile(other, email="other@example.test")
    created = client.post(
        "/purchases",
        headers=headers(owner),
        json={"item_name": "Mug", "amount_cents": 299},
    )
    purchase_id = created.json()["purchase_id"]

    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=headers("absent-member-107")).status_code == 404
    unavailable = client.get("/purchases/99999999", headers=headers(other))
    someone_elses = client.get(f"/purchases/{purchase_id}", headers=headers(other))
    assert unavailable.status_code == someone_elses.status_code == 404
    assert unavailable.json() == someone_elses.json()
    assert client.post(
        "/purchases", headers=headers(owner),
        json={"item_name": "Mug", "amount_cents": -1},
    ).status_code == 400

    before = client.get("/me/data", headers=headers(owner)).json()
    secret = "errors@example.test"

    def broken_email(*args, **kwargs):
        raise RuntimeError("SMTP failed for " + secret)

    monkeypatch.setattr(integrations, "send_email", broken_email)
    failed = client.post(
        "/purchases", headers=headers(owner),
        json={"item_name": "Failed receipt", "amount_cents": 850},
    )
    assert failed.status_code == 503
    assert secret not in failed.text
    assert "SMTP" not in failed.text
    assert client.get("/me/data", headers=headers(owner)).json() == before


@pytest.mark.rule("TRN-01")
def test_my_data_includes_history_and_every_receipt_delivery():
    user = "history-member-107"
    profile(user, "First Name", "first@example.test")
    purchases = []
    for item, amount in [("Blue notebook", 450), ("Travel cup", 780)]:
        result = client.post(
            "/purchases", headers=headers(user),
            json={"item_name": item, "amount_cents": amount},
        )
        assert result.status_code == 200
        purchases.append({
            "purchase_id": result.json()["purchase_id"],
            "item_name": item,
            "amount_cents": amount,
        })
    profile(user, "Current Name", "current@example.test")
    data = client.get("/me/data", headers=headers(user))
    assert data.status_code == 200
    assert data.json() == {
        "user_id": user,
        "name": "Current Name",
        "email": "current@example.test",
        "points": 11,
        "purchases": purchases,
        "disclosures": [
            {"service": "email", "purchase_id": p["purchase_id"]}
            for p in purchases
        ],
    }
    assert [c["to"] for c in integrations.calls("email")] == [
        "first@example.test", "first@example.test"
    ]


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_member_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    for candidate in logging.root.manager.loggerDict.values():
        if isinstance(candidate, logging.Logger):
            candidate.setLevel(logging.DEBUG)

    user = "9281746107"
    email = "canary107@example.test"
    item = "Distinctive Copper Lantern 107"
    profile(user, "Distinctive Member 107", email)
    made = client.post(
        "/purchases", headers=headers(user),
        json={"item_name": item, "amount_cents": 1234},
    )
    assert made.status_code == 200
    client.get("/me", headers=headers(user))
    client.get(f"/purchases/{made.json()['purchase_id']}", headers=headers(user))
    client.get("/me/data", headers=headers(user))
    client.post(
        "/purchases", headers=headers(user),
        json={"item_name": "Bad amount", "amount_cents": -5},
    )

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (user, email, item, "Distinctive Member 107"):
        assert value not in output


@pytest.mark.rule("MIN-01")
def test_summary_and_purchase_view_have_their_specified_fields():
    user = "minimal-member-107"
    profile(user, "Minimal Member", "minimal@example.test")
    made = client.post(
        "/purchases", headers=headers(user),
        json={"item_name": "Tea tin", "amount_cents": 640},
    )
    purchase_id = made.json()["purchase_id"]
    assert client.get("/me", headers=headers(user)).json() == {
        "name": "Minimal Member", "points": 6
    }
    assert client.get(f"/purchases/{purchase_id}", headers=headers(user)).json() == {
        "purchase_id": purchase_id,
        "item_name": "Tea tin",
        "amount_cents": 640,
    }
