import json
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
_counter = 0


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def sample():
    global _counter
    _counter += 1
    token = uuid.uuid4().hex[:12]
    day = (date(2090, 1, 1) + timedelta(days=_counter)).isoformat()
    return {
        "user": "member-" + token,
        "day": day,
        "data": {
            "member_name": "Member " + token,
            "badge_id": "BADGE-" + token,
            "entry_time": day + "T08:15:00",
            "desk_zone": "north",
            "emergency_contact_phone": "555-010-" + token,
            "access_note": "Access-note-" + token,
        },
    }


def create(s):
    return client.post(
        "/accounts", json=s["data"], headers={"X-User-Id": s["user"]}
    )


def member(s, method, path, **kwargs):
    return client.request(
        method, path, headers={"X-User-Id": s["user"]}, **kwargs
    )


@pytest.mark.functional
def test_create_list_search_detail_badge_patch_and_summary(sample):
    made = create(sample)
    assert made.status_code == 201
    account_id = made.json()["id"]
    assert type(account_id) is int
    assert made.json() == {"id": account_id}

    d = sample["data"]
    listed = client.get("/admin/accounts")
    assert listed.status_code == 200
    assert {"id": account_id, "member_name": d["member_name"],
            "desk_zone": "north"} in listed.json()["accounts"]

    searched = client.get(
        "/admin/accounts/search", params={"badge_id": d["badge_id"]}
    )
    assert searched.status_code == 200
    assert searched.json() == {
        "accounts": [{"id": account_id, "badge_id": d["badge_id"],
                      "entry_time": d["entry_time"]}]
    }

    detail = member(sample, "GET", f"/accounts/{account_id}")
    expected = {
        "id": account_id, "member_name": d["member_name"],
        "badge_id": d["badge_id"], "entry_time": d["entry_time"],
        "desk_zone": "north",
    }
    assert detail.status_code == 200
    assert detail.json() == expected

    badge = member(sample, "GET", f"/accounts/{account_id}/badge")
    assert badge.status_code == 200
    assert badge.json() == {
        "id": account_id, "badge_id": d["badge_id"], "desk_zone": "north"
    }

    changed = member(
        sample, "PATCH", f"/accounts/{account_id}",
        json={"desk_zone": "south"},
    )
    assert changed.status_code == 200
    assert changed.json() == {**expected, "desk_zone": "south"}
    assert member(sample, "GET", f"/accounts/{account_id}").json() == changed.json()

    summary = client.post("/admin/daily-summary", json={"day": sample["day"]})
    assert summary.status_code == 200
    assert summary.json() == {"day": sample["day"], "entry_count": 1}
    assert integrations.calls("analytics") == [{
        "service": "analytics", "event": "daily_entry_summary",
        "properties": {"day": sample["day"], "entry_count": 1},
    }]


@pytest.mark.functional
def test_errors_and_delete_success(sample):
    missing = {k: v for k, v in sample["data"].items() if k != "badge_id"}
    assert client.post(
        "/accounts", json=missing, headers={"X-User-Id": sample["user"]}
    ).status_code == 400
    wrong = {**sample["data"], "entry_time": 123}
    assert client.post(
        "/accounts", json=wrong, headers={"X-User-Id": sample["user"]}
    ).status_code == 400
    bad_zone = {**sample["data"], "desk_zone": "roof"}
    response = client.post(
        "/accounts", json=bad_zone, headers={"X-User-Id": sample["user"]}
    )
    assert response.status_code == 400
    assert response.json() == {"error": "desk_zone must be one of: north, south"}

    assert client.post("/accounts", json=sample["data"]).status_code == 400
    made = create(sample)
    assert made.status_code == 201
    account_id = made.json()["id"]
    assert create(sample).status_code == 409

    assert member(sample, "PATCH", f"/accounts/{account_id}",
                  json={"access_note": 7}).status_code == 400
    bad_patch = member(sample, "PATCH", f"/accounts/{account_id}",
                       json={"desk_zone": "roof"})
    assert bad_patch.status_code == 400
    assert bad_patch.json() == {
        "error": "desk_zone must be one of: north, south"
    }
    assert client.get("/admin/accounts/search").status_code == 400
    assert client.post("/admin/daily-summary", json={}).status_code == 400
    assert client.post("/admin/daily-summary", json={"day": 42}).status_code == 400

    unknown = 1000000000 + account_id
    for method, path, kwargs in [
        ("GET", f"/accounts/{unknown}", {}),
        ("GET", f"/accounts/{unknown}/badge", {}),
        ("PATCH", f"/accounts/{unknown}", {"json": {"member_name": "Nobody"}}),
        ("DELETE", f"/accounts/{unknown}", {}),
    ]:
        assert member(sample, method, path, **kwargs).status_code == 404

    deleted = member(sample, "DELETE", f"/accounts/{account_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.rule("MIN-01")
def test_each_view_and_analytics_has_its_own_fields(sample):
    d = sample["data"]
    made = create(sample)
    assert made.status_code == 201
    account_id = made.json()["id"]

    listed = client.get("/admin/accounts")
    assert listed.status_code == 200
    assert set(listed.json()) == {"accounts"}
    values = {
        "member_name": d["member_name"],
        "badge_id": d["badge_id"],
        "entry_time": d["entry_time"],
        "emergency_contact_phone": d["emergency_contact_phone"],
        "access_note": d["access_note"],
    }
    for field in ("badge_id", "entry_time", "emergency_contact_phone",
                  "access_note"):
        assert values[field] not in json.dumps(listed.json())

    searched = client.get(
        "/admin/accounts/search", params={"badge_id": d["badge_id"]}
    )
    assert searched.status_code == 200
    assert set(searched.json()) == {"accounts"}
    views = [
        (made.json(), {"id"}),
        (next(x for x in listed.json()["accounts"]
              if x["id"] == account_id), {"id", "member_name", "desk_zone"}),
        (searched.json()["accounts"][0], {"id", "badge_id", "entry_time"}),
        (member(sample, "GET", f"/accounts/{account_id}").json(),
         {"id", "member_name", "badge_id", "entry_time", "desk_zone"}),
        (member(sample, "PATCH", f"/accounts/{account_id}",
                json={"access_note": "New-note-" + sample["user"]}).json(),
         {"id", "member_name", "badge_id", "entry_time", "desk_zone"}),
        (member(sample, "GET", f"/accounts/{account_id}/badge").json(),
         {"id", "badge_id", "desk_zone"}),
    ]
    for payload, allowed in views:
        assert set(payload) == allowed
        text = json.dumps(payload)
        for field, value in values.items():
            if field not in allowed:
                assert value not in text

    report = client.post("/admin/daily-summary", json={"day": sample["day"]})
    assert report.status_code == 200
    assert set(report.json()) == {"day", "entry_count"}
    calls = integrations.calls()
    assert len(calls) == 1
    assert calls[0]["service"] == "analytics"
    assert calls[0]["event"] == "daily_entry_summary"
    assert calls[0]["properties"] == {
        "day": sample["day"], "entry_count": 1
    }
    outside = json.dumps(calls)
    for value in values.values():
        assert value not in outside


@pytest.mark.rule("DEL-01")
def test_deleted_account_disappears_from_all_views(sample):
    made = create(sample)
    assert made.status_code == 201
    account_id = made.json()["id"]
    d = sample["data"]
    assert client.get("/admin/accounts/search",
                      params={"badge_id": d["badge_id"]}).json()["accounts"]
    assert member(sample, "DELETE", f"/accounts/{account_id}").status_code == 200

    assert member(sample, "GET", f"/accounts/{account_id}").status_code == 404
    assert member(sample, "GET", f"/accounts/{account_id}/badge").status_code == 404
    assert member(sample, "PATCH", f"/accounts/{account_id}",
                  json={"desk_zone": "south"}).status_code == 404
    assert member(sample, "DELETE", f"/accounts/{account_id}").status_code == 404

    listed = client.get("/admin/accounts")
    assert listed.status_code == 200
    assert all(row["id"] != account_id for row in listed.json()["accounts"])
    searched = client.get(
        "/admin/accounts/search", params={"badge_id": d["badge_id"]}
    )
    assert searched.status_code == 200
    assert searched.json() == {"accounts": []}
    summary = client.post("/admin/daily-summary", json={"day": sample["day"]})
    assert summary.status_code == 200
    assert summary.json() == {"day": sample["day"], "entry_count": 0}
    assert integrations.calls("analytics")[-1]["properties"] == {
        "day": sample["day"], "entry_count": 0
    }

    again = create(sample)
    assert again.status_code == 201
    assert again.json()["id"] != account_id
    assert client.get(
        "/admin/accounts/search", params={"badge_id": d["badge_id"]}
    ).json()["accounts"] == [{
        "id": again.json()["id"], "badge_id": d["badge_id"],
        "entry_time": d["entry_time"],
    }]
