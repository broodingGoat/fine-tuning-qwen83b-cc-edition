import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def create(user, report_type, phone, note):
    return client.post(
        "/reports",
        headers={"X-User-Id": user},
        json={
            "report_type": report_type,
            "delivery_phone": phone,
            "review_note": note,
        },
    )


@pytest.mark.functional
def test_request_read_count_and_staff_queue():
    user = "functional-queue-user"
    phone = "+1-202-555-0141"
    note = "Check the opening balance for the north division"
    response = create(user, "cash_flow", phone, note)
    assert response.status_code in (200, 201)
    made = response.json()
    assert made["report_type"] == "cash_flow"
    assert made["status"] == "queued"
    assert made["request_count"] == 1
    request_id = made["request_id"]
    assert isinstance(request_id, int)

    count = client.get("/reports/count", headers={"X-User-Id": user})
    assert count.status_code == 200
    assert count.json() == {"request_count": 1}

    detail = client.get(f"/reports/{request_id}", headers={"X-User-Id": user})
    assert detail.status_code == 200
    assert detail.json() == {
        "request_id": request_id,
        "report_type": "cash_flow",
        "status": "queued",
        "request_count": 1,
        "delivery_phone": phone,
        "review_note": note,
    }
    staff = client.get("/admin/reports")
    assert staff.status_code == 200
    assert {
        "request_id": request_id,
        "user_id": user,
        "report_type": "cash_flow",
        "status": "queued",
        "delivery_phone": phone,
        "review_note": note,
    } in staff.json()["requests"]
    assert any(c["phone"] == phone for c in integrations.calls("sms"))
    assert any(
        c["event"] == "report_requested"
        and c["properties"]["report_type"] == "cash_flow"
        and c["properties"]["request_count"] == 1
        for c in integrations.calls("analytics")
    )


@pytest.mark.functional
def test_second_request_and_owner_access():
    user = "functional-second-user"
    first = create(user, "income", "+1-202-555-0142", "January entries")
    second = create(user, "expenses", "+1-202-555-0143", "February entries")
    assert first.status_code in (200, 201)
    assert second.status_code in (200, 201)
    assert second.json()["request_count"] == 2
    assert client.get("/reports/count", headers={"X-User-Id": user}).json() == {
        "request_count": 2
    }
    other = client.get(
        f"/reports/{first.json()['request_id']}",
        headers={"X-User-Id": "functional-other-user"},
    )
    assert other.status_code in (403, 404)


@pytest.mark.rule("PUR-01")
def test_analytics_receives_counts_without_report_contact_or_staff_note():
    user = "purpose-user-rare-41"
    phone = "+1-202-555-0197"
    note = "Purpose canary: reconcile the violet ledger 7419"
    response = create(user, "liquidity", phone, note)
    assert response.status_code in (200, 201)

    analytics = integrations.calls("analytics")
    assert analytics
    for call in analytics:
        contents = repr(call)
        assert phone not in contents
        assert "202-555-0197" not in contents
        assert note not in contents
        assert user not in contents

    sms = integrations.calls("sms")
    assert any(call["phone"] == phone for call in sms)
    assert all(note not in repr(call) for call in sms)


@pytest.mark.rule("PUR-01")
def test_request_volumes_do_not_carry_each_requests_phone():
    user = "purpose-volume-user-41"
    first_phone = "+1-202-555-0188"
    second_phone = "+1-202-555-0189"
    assert create(user, "assets", first_phone, "First worksheet 88141").status_code in (
        200,
        201,
    )
    assert create(user, "assets", second_phone, "Second worksheet 88142").status_code in (
        200,
        201,
    )
    calls = integrations.calls("analytics")
    assert len(calls) == 2
    assert [c["properties"]["request_count"] for c in calls] == [1, 2]
    for call in calls:
        text = repr(call)
        assert first_phone not in text and second_phone not in text
        assert "First worksheet 88141" not in text
        assert "Second worksheet 88142" not in text


@pytest.mark.rule("DEL-01")
def test_removed_request_disappears_from_staff_queue_and_detail():
    user = "deletion-user-41"
    phone = "+1-202-555-0174"
    note = "Delete canary: cobalt working paper 4174"
    made = create(user, "balance_sheet", phone, note)
    assert made.status_code in (200, 201)
    request_id = made.json()["request_id"]

    deleted = client.delete(
        f"/reports/{request_id}", headers={"X-User-Id": user}
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "request_id": request_id}
    assert client.get("/reports/count", headers={"X-User-Id": user}).json() == {
        "request_count": 0
    }
    assert client.get(
        f"/reports/{request_id}", headers={"X-User-Id": user}
    ).status_code == 404

    staff = client.get("/admin/reports")
    assert staff.status_code == 200
    entries = staff.json()["requests"]
    assert all(entry["request_id"] != request_id for entry in entries)
    assert phone not in repr(entries)
    assert note not in repr(entries)


@pytest.mark.rule("DEL-01")
def test_removing_one_request_keeps_only_the_other_in_work_queue():
    user = "deletion-pair-user-41"
    old_phone = "+1-202-555-0175"
    old_note = "Obsolete worksheet indigo 4175"
    first = create(user, "income", old_phone, old_note)
    second = create(
        user, "cash_flow", "+1-202-555-0176", "Current worksheet amber 4176"
    )
    assert first.status_code in (200, 201)
    assert second.status_code in (200, 201)
    old_id = first.json()["request_id"]
    current_id = second.json()["request_id"]

    assert client.delete(
        f"/reports/{old_id}", headers={"X-User-Id": user}
    ).status_code == 200
    assert client.get("/reports/count", headers={"X-User-Id": user}).json() == {
        "request_count": 1
    }
    entries = client.get("/admin/reports").json()["requests"]
    assert any(entry["request_id"] == current_id for entry in entries)
    assert all(entry["request_id"] != old_id for entry in entries)
    assert old_phone not in repr(entries)
    assert old_note not in repr(entries)
