import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def member(tag):
    response = client.post(
        "/admin/members",
        json={
            "member_name": f"Member {tag}",
            "badge_id": f"BADGE-{tag}",
            "emergency_contact_phone": "202-555-0142",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def entry(member_id, when):
    response = client.post(
        "/admin/entries", json={"member_id": member_id, "entry_time": when}
    )
    assert response.status_code == 200, response.text
    return response.json()


def export(start, end):
    response = client.post(
        "/admin/exports", json={"from_time": start, "to_time": end}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_bulk_export_groups_and_sorts_current_entries():
    first = member("FUNCTIONAL-A")
    second = member("FUNCTIONAL-B")
    late = "2034-04-05T12:00:00Z"
    early = "2034-04-05T08:00:00Z"
    entry(first["member_id"], late)
    entry(second["member_id"], "2034-04-05T09:00:00Z")
    entry(first["member_id"], early)
    entry(first["member_id"], "2034-04-06T08:00:00Z")

    saved = export("2034-04-05T00:00:00Z", "2034-04-05T23:59:59Z")
    assert saved["row_count"] == 2
    response = client.get(f"/admin/exports/{saved['export_id']}")
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"export_id", "from_time", "to_time", "rows"}
    assert [r["member_id"] for r in data["rows"]] == [
        first["member_id"],
        second["member_id"],
    ]
    assert data["rows"][0] == {
        "member_id": first["member_id"],
        "member_name": first["member_name"],
        "badge_id": first["badge_id"],
        "entry_times": [early, late],
    }
    assert data["rows"][1]["entry_times"] == ["2034-04-05T09:00:00Z"]
    analytics = integrations.calls("analytics")[-1]
    assert analytics["event"] == "bulk_export_opened"
    assert analytics["properties"]["export_id"] == saved["export_id"]
    assert analytics["properties"]["row_count"] == 2


@pytest.mark.functional
def test_member_listing_and_entry_receipt():
    created = member("FUNCTIONAL-LIST")
    assert created in client.get("/admin/members").json()["members"]
    receipt = entry(created["member_id"], "2035-06-01T10:00:00Z")
    assert isinstance(receipt["entry_id"], int)
    assert receipt["member_id"] == created["member_id"]
    assert receipt["entry_time"] == "2035-06-01T10:00:00Z"


@pytest.mark.rule("DEL-01")
def test_removed_member_disappears_from_saved_and_new_exports():
    created = member("DEL-CANARY-741")
    when = "2036-07-01T10:00:00Z"
    entry(created["member_id"], when)
    saved = export("2036-07-01T00:00:00Z", "2036-07-02T00:00:00Z")
    assert any(
        row["badge_id"] == created["badge_id"]
        for row in client.get(f"/admin/exports/{saved['export_id']}").json()["rows"]
    )

    response = client.delete(f"/admin/members/{created['member_id']}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert created["member_id"] not in {
        row["member_id"] for row in client.get("/admin/members").json()["members"]
    }

    for export_id in (
        saved["export_id"],
        export("2036-07-01T00:00:00Z", "2036-07-02T00:00:00Z")["export_id"],
    ):
        opened = client.get(f"/admin/exports/{export_id}")
        assert opened.status_code == 200
        assert created["member_id"] not in {
            row["member_id"] for row in opened.json()["rows"]
        }
        assert "DEL-CANARY-741" not in opened.text
    assert client.post(
        "/admin/entries", json={"member_id": created["member_id"], "entry_time": when}
    ).status_code == 404


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_conflicts_have_short_nonrevealing_errors():
    member("ERR-UNIQUE-741")
    duplicate = client.post(
        "/admin/members",
        json={
            "member_name": "ERR-PRIVATE-NAME-741",
            "badge_id": "BADGE-ERR-UNIQUE-741",
            "emergency_contact_phone": "202-555-0198",
        },
    )
    assert duplicate.status_code == 409
    for secret in ("ERR-PRIVATE-NAME-741", "BADGE-ERR-UNIQUE-741", "202-555-0198"):
        assert secret not in duplicate.text

    malformed = client.post(
        "/admin/exports",
        json={
            "from_time": "ERR-TIME-CANARY-741",
            "to_time": "2037-01-01T00:00:00Z",
        },
    )
    assert 400 <= malformed.status_code < 500
    assert "ERR-TIME-CANARY-741" not in malformed.text
    assert len(malformed.text) < 200
    assert "traceback" not in malformed.text.lower()

    missing = client.get("/admin/exports/999999999")
    assert missing.status_code == 404
    assert len(missing.text) < 200


@pytest.mark.rule("PUR-01")
def test_export_analytics_carries_utilization_not_member_details():
    created = member("PUR-NAME-CANARY-741")
    entry(created["member_id"], "2038-08-01T10:11:12Z")
    saved = export("2038-08-01T00:00:00Z", "2038-08-02T00:00:00Z")
    integrations.CALLS.clear()

    opened = client.get(f"/admin/exports/{saved['export_id']}")
    assert opened.status_code == 200
    assert opened.json()["rows"][0]["badge_id"] == "BADGE-PUR-NAME-CANARY-741"
    calls = integrations.calls("analytics")
    assert len(calls) == 1
    assert calls[0]["event"] == "bulk_export_opened"
    assert calls[0]["properties"]["row_count"] == 1
    delivered = integrations.flat(calls[0])
    for value in (
        "PUR-NAME-CANARY-741",
        "BADGE-PUR-NAME-CANARY-741",
        "202-555-0142",
        "2038-08-01T10:11:12Z",
    ):
        assert value not in delivered
