import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def new_member():
    token = uuid.uuid4().hex
    member = {
        "member_id": f"member-{token}",
        "member_name": f"Example Member {token}",
        "badge_id": f"BADGE-{token}",
        "sms_phone": "+1-202-555-0147",
    }
    response = client.post("/admin/members", json=member)
    assert response.status_code == 200
    return member


def enter(member, when):
    response = client.post(
        "/entries",
        headers={"X-User-Id": member["member_id"]},
        json={"entry_time": when},
    )
    assert response.status_code == 200
    return response.json()


def mine(member):
    return client.get("/me/data", headers={"X-User-Id": member["member_id"]})


@pytest.mark.functional
def test_entry_and_text_receipt():
    member = new_member()
    entry = enter(member, "2026-12-10T09:15:00Z")
    assert set(entry) == {"entry_id", "entry_time", "badge_id"}
    assert entry["badge_id"] == member["badge_id"]
    assert entry["entry_time"] == "2026-12-10T09:15:00Z"

    sent = integrations.calls("sms")
    assert len(sent) == 1
    assert sent[0]["phone"] == member["sms_phone"]
    assert entry["entry_time"] in sent[0]["text"]


@pytest.mark.functional
def test_member_view_and_admin_audit_shapes():
    member = new_member()
    entry = enter(member, "2026-12-10T10:20:00Z")

    response = mine(member)
    assert response.status_code == 200
    view = response.json()
    assert set(view) == {"member", "entries", "deliveries"}
    assert view["member"] == member
    assert any(item["entry_id"] == entry["entry_id"] for item in view["entries"])

    audit = client.get("/admin/audit")
    assert audit.status_code == 200
    inventory = audit.json()
    assert set(inventory) == {"members", "entries", "deliveries"}
    assert member in inventory["members"]
    assert any(
        item["member_id"] == member["member_id"]
        and item["entry_id"] == entry["entry_id"]
        for item in inventory["entries"]
    )


@pytest.mark.rule("DEL-01")
def test_closing_membership_removes_profile_entries_and_delivery_history():
    member = new_member()
    first = enter(member, "2026-12-10T08:01:00Z")
    second = enter(member, "2026-12-10T12:37:00Z")

    response = client.delete("/me", headers={"X-User-Id": member["member_id"]})
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert mine(member).status_code == 404

    inventory = client.get("/admin/audit").json()
    assert all(m["member_id"] != member["member_id"] for m in inventory["members"])
    assert all(e["member_id"] != member["member_id"] for e in inventory["entries"])
    assert all(d["member_id"] != member["member_id"] for d in inventory["deliveries"])
    assert not any(
        e["entry_id"] in {first["entry_id"], second["entry_id"]}
        for e in inventory["entries"]
    )


@pytest.mark.rule("DEL-01")
def test_reusing_closed_member_id_does_not_restore_old_history():
    member = new_member()
    enter(member, "2026-12-10T07:44:00Z")
    assert client.delete(
        "/me", headers={"X-User-Id": member["member_id"]}
    ).status_code == 200

    replacement = dict(member)
    replacement["member_name"] = "Replacement Example"
    replacement["badge_id"] = "REPLACEMENT-" + uuid.uuid4().hex
    assert client.post("/admin/members", json=replacement).status_code == 200

    view = mine(replacement).json()
    assert view["member"] == replacement
    assert view["entries"] == []
    assert view["deliveries"] == []


@pytest.mark.rule("TRN-01")
def test_member_data_includes_every_entry_and_actual_sms_delivery():
    member = new_member()
    times = ["2026-12-10T09:05:00Z", "2026-12-10T17:42:00Z"]
    entries = [enter(member, when) for when in times]
    calls = integrations.calls("sms")
    assert len(calls) == 2

    response = mine(member)
    assert response.status_code == 200
    view = response.json()
    assert view["member"] == member
    assert sorted(view["entries"], key=lambda x: x["entry_id"]) == sorted(
        entries, key=lambda x: x["entry_id"]
    )

    deliveries = view["deliveries"]
    assert len(deliveries) == 2
    for entry, call in zip(entries, calls):
        assert {
            "entry_id": entry["entry_id"],
            "service": "sms",
            "phone": call["phone"],
            "text": call["text"],
        } in deliveries


@pytest.mark.rule("TRN-01")
def test_data_view_accounts_for_the_caller_without_mixing_members():
    first = new_member()
    second = new_member()
    first_entry = enter(first, "2026-12-10T06:11:00Z")
    second_entry = enter(second, "2026-12-10T19:53:00Z")

    view = mine(first).json()
    assert view["member"] == first
    assert first_entry in view["entries"]
    assert second_entry not in view["entries"]
    assert {d["entry_id"] for d in view["deliveries"]} == {
        first_entry["entry_id"]
    }
    assert {d["service"] for d in view["deliveries"]} == {"sms"}
