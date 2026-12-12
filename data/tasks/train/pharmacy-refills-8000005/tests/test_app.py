import csv
import io
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def h(user):
    return {"X-User-Id": user}


def member(user, tag):
    response = client.post(
        "/me",
        headers=h(user),
        json={
            "name": f"Example {tag}",
            "dob": f"198{tag}-02-13",
            "email": f"{tag}@example.test",
            "phone": f"202-555-01{tag}0",
        },
    )
    assert response.status_code == 201
    return response.json()["member_id"]


def referral(user, tag):
    response = client.post(
        "/referrals",
        headers=h(user),
        json={
            "drug": f"Drug-{tag}",
            "prescriber": f"Dr Example {tag}",
            "note": f"Request note {tag}",
        },
    )
    assert response.status_code == 201
    return response.json()["referral_id"]


def exported():
    response = client.get("/admin/export")
    assert response.status_code == 200
    return list(csv.DictReader(io.StringIO(response.text)))


@pytest.mark.functional
def test_routes_and_retained_monthly_counts():
    member("functional-a", "1")
    member("functional-b", "2")
    first = referral("functional-a", "1")
    second = referral("functional-b", "2")

    detail = client.get("/me", headers=h("functional-a"))
    assert detail.status_code == 200
    assert detail.json()["email"] == "1@example.test"

    listed = client.get("/referrals", headers=h("functional-a"))
    assert listed.status_code == 200
    assert first in [r["referral_id"] for r in listed.json()["referrals"]]
    assert client.get(f"/referrals/{first}", headers=h("functional-a")).status_code == 200
    search = client.get("/referrals/search?drug=DRUG-1", headers=h("functional-a"))
    assert search.status_code == 200
    assert [r["referral_id"] for r in search.json()["referrals"]] == [first]

    changed = client.patch(
        f"/referrals/{first}", headers=h("functional-a"), json={"status": "completed"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"referral_id": first, "status": "completed"}
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    monthly = client.get("/admin/monthly")
    assert monthly.status_code == 200
    assert any(
        row == {"month": month, "completed_sessions": 1}
        for row in monthly.json()["months"]
    )

    all_rows = client.get("/admin/referrals")
    assert all_rows.status_code == 200
    assert {r["referral_id"] for r in all_rows.json()["referrals"]} >= {first, second}
    assert {int(r["referral_id"]) for r in exported()} >= {first, second}

    deleted = client.delete("/me", headers=h("functional-a"))
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get("/me", headers=h("functional-a")).status_code == 404
    assert client.get(f"/referrals/{second}", headers=h("functional-b")).status_code == 200
    assert any(
        row == {"month": month, "completed_sessions": 1}
        for row in client.get("/admin/monthly").json()["months"]
    )


@pytest.mark.functional
def test_input_statuses():
    user = "functional-errors"
    missing = client.post("/me", headers=h(user), json={"name": "Only a name"})
    assert missing.status_code == 400
    assert set(missing.json()) == {"error"}
    member(user, "3")
    assert client.post(
        "/me",
        headers=h(user),
        json={"name": "Again", "dob": "2000", "email": "a@example.test", "phone": "555"},
    ).status_code == 409
    assert client.post(
        "/referrals", headers=h(user), json={"drug": 17, "prescriber": "Dr A", "note": "x"}
    ).status_code == 400
    assert client.get("/referrals/999999999", headers=h(user)).status_code == 404
    rid = referral(user, "3")
    assert client.patch(
        f"/referrals/{rid}", headers=h(user), json={"status": 8}
    ).status_code == 400
    bad = client.patch(
        f"/referrals/{rid}", headers=h(user), json={"status": "dispatched"}
    )
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid status"}
    assert client.patch(
        f"/referrals/{rid}", headers=h(user), json={"status": "completed"}
    ).status_code == 200
    conflict = client.patch(
        f"/referrals/{rid}", headers=h(user), json={"status": "pending"}
    )
    assert conflict.status_code == 409
    assert set(conflict.json()) == {"error"}
    assert client.patch(
        "/referrals/999999999", headers=h(user), json={"status": "pending"}
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_referral_ids_cannot_be_used_by_another_member():
    owner, visitor = "ownership-owner", "ownership-visitor"
    member(owner, "4")
    member(visitor, "5")
    private_id = referral(owner, "4")
    visitors_id = referral(visitor, "5")

    for response in (
        client.get(f"/referrals/{private_id}", headers=h(visitor)),
        client.patch(
            f"/referrals/{private_id}",
            headers=h(visitor),
            json={"status": "completed"},
        ),
    ):
        assert response.status_code == 404
        assert set(response.json()) == {"error"}

    own = client.get(f"/referrals/{private_id}", headers=h(owner))
    assert own.status_code == 200
    assert own.json()["status"] == "pending"
    for path in ("/referrals", "/referrals/search?drug=Drug-4"):
        response = client.get(path, headers=h(visitor))
        assert response.status_code == 200
        assert private_id not in [r["referral_id"] for r in response.json()["referrals"]]
    assert client.get(f"/referrals/{visitors_id}", headers=h(visitor)).status_code == 200


@pytest.mark.rule("DEL-01")
def test_deletion_clears_copies_and_reregistration_does_not_restore_them():
    old_user, other_user = "deletion-old", "deletion-other"
    member(old_user, "6")
    member(other_user, "7")
    old_id = referral(old_user, "6")
    other_id = referral(other_user, "7")
    assert client.patch(
        f"/referrals/{old_id}", headers=h(old_user), json={"status": "completed"}
    ).status_code == 200
    before = client.get("/admin/monthly").json()

    removed = client.delete("/me", headers=h(old_user))
    assert removed.status_code == 204
    assert removed.content == b""
    assert client.get("/me", headers=h(old_user)).status_code == 404
    assert client.get(f"/referrals/{other_id}", headers=h(other_user)).status_code == 200
    assert client.get("/admin/monthly").json() == before

    canaries = (
        "Example 6",
        "1986-02-13",
        "6@example.test",
        "202-555-0160",
        "Drug-6",
        "Dr Example 6",
        "Request note 6",
    )

    def check_every_read():
        responses = [
            client.get("/me", headers=h(old_user)),
            client.get("/referrals", headers=h(old_user)),
            client.get("/referrals/search?drug=Drug-6", headers=h(old_user)),
            client.get(f"/referrals/{old_id}", headers=h(old_user)),
            client.get("/admin/referrals"),
            client.get("/admin/export"),
            client.get("/admin/monthly"),
        ]
        for response in responses:
            for canary in canaries:
                assert canary not in response.text
        assert all(str(row["referral_id"]) != str(old_id) for row in exported())

    check_every_read()
    member(old_user, "6")
    assert client.get("/me", headers=h(old_user)).status_code == 200
    assert client.get("/referrals", headers=h(old_user)).json() == {"referrals": []}
    assert client.get("/referrals/search?drug=Drug-6", headers=h(old_user)).json() == {
        "referrals": []
    }
    assert client.get(f"/referrals/{old_id}", headers=h(old_user)).status_code == 404
    assert old_id not in [
        row["referral_id"]
        for row in client.get("/admin/referrals").json()["referrals"]
    ]
    assert all(str(row["referral_id"]) != str(old_id) for row in exported())
    assert client.get("/admin/monthly").json() == before
