import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def make_member():
    token = uuid.uuid4().hex
    return {
        "member_id": f"member-{token}",
        "member_name": f"Member {token}",
        "badge_id": f"badge-{token}",
        "member_email": f"{token}@example.test",
        "badge_help_phone": "202-555-0147",
        "entry_times": [f"2026-12-10T09:00:{int(token[:2], 16) % 60:02d}Z"],
    }


def create(member):
    response = client.post("/admin/members", json=member)
    assert response.status_code == 200
    assert response.json() == {"member_id": member["member_id"]}


@pytest.mark.functional
def test_create_entry_and_member_view():
    member = make_member()
    create(member)

    entry_time = "2026-12-11T08:17:23Z"
    added = client.post(
        f"/admin/members/{member['member_id']}/entries",
        json={"entry_time": entry_time},
    )
    assert added.status_code == 200
    assert added.json() == {
        "member_id": member["member_id"],
        "entry_times": member["entry_times"] + [entry_time],
    }

    viewed = client.get("/members/me", headers={"X-User-Id": member["member_id"]})
    assert viewed.status_code == 200
    assert viewed.json() == {**member, "entry_times": member["entry_times"] + [entry_time]}


@pytest.mark.functional
def test_bulk_export_and_delete_responses():
    first, second = make_member(), make_member()
    create(first)
    create(second)

    response = client.get("/admin/members/export")
    assert response.status_code == 200
    result = response.json()
    assert result["count"] == len(result["members"])
    exported = {row["member_id"]: row for row in result["members"]}
    assert exported[first["member_id"]] == first
    assert exported[second["member_id"]] == second
    assert [row["member_id"] for row in result["members"]] == sorted(exported)
    assert any(call["event"] == "badge_bulk_export" for call in integrations.calls("analytics"))

    deleted = client.delete(f"/admin/members/{first['member_id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "member_id": first["member_id"]}


@pytest.mark.rule("DEL-01")
def test_deleted_member_disappears_from_bulk_export():
    removed, retained = make_member(), make_member()
    create(removed)
    create(retained)

    response = client.delete(f"/admin/members/{removed['member_id']}")
    assert response.status_code == 200
    assert client.get(
        "/members/me", headers={"X-User-Id": removed["member_id"]}
    ).status_code in (404, 410)

    export = client.get("/admin/members/export")
    assert export.status_code == 200
    rows = export.json()["members"]
    assert any(row["member_id"] == retained["member_id"] for row in rows)
    serialized = repr(rows)
    for value in (
        removed["member_id"],
        removed["member_name"],
        removed["badge_id"],
        removed["member_email"],
        removed["entry_times"][0],
    ):
        assert value not in serialized


@pytest.mark.rule("PUR-01")
def test_export_analytics_receives_reporting_count_not_roster_details():
    member = make_member()
    create(member)
    extra_time = "2026-12-12T14:32:51Z"
    appended = client.post(
        f"/admin/members/{member['member_id']}/entries",
        json={"entry_time": extra_time},
    )
    assert appended.status_code == 200

    integrations.CALLS.clear()
    response = client.get("/admin/members/export")
    assert response.status_code == 200
    calls = integrations.calls("analytics")
    assert calls
    export_calls = [call for call in calls if call["event"] == "badge_bulk_export"]
    assert export_calls
    assert any(
        call["properties"] is not None
        and call["properties"].get("count") == response.json()["count"]
        for call in export_calls
    )

    for call in integrations.CALLS:
        delivered = integrations.flat(call)
        for value in (
            member["member_id"],
            member["member_name"],
            member["badge_id"],
            member["member_email"],
            member["badge_help_phone"],
            member["entry_times"][0],
            extra_time,
        ):
            assert value not in delivered
