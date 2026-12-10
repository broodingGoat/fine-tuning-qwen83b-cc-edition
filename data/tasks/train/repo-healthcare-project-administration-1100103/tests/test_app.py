import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)
DETAIL_FIELDS = {
    "request_id",
    "patient_chart_id",
    "requested_scope",
    "justification",
    "status",
}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def staff(label):
    token = uuid.uuid4().hex[:12]
    staff_id = f"{label}-{token}"
    email = f"{label}.{token}@example.test"
    response = client.post(
        "/admin/staff",
        json={
            "staff_id": staff_id,
            "display_name": f"{label} Coordinator",
            "work_email": email,
            "access_scopes": ["ward-a"],
        },
    )
    assert response.status_code == 200, response.text
    return staff_id, email


def create_request(staff_id, chart=None, phone="202-555-0147"):
    chart = chart or f"chart-{uuid.uuid4().hex[:10]}"
    response = client.post(
        "/access-requests",
        headers={"X-User-Id": staff_id},
        json={
            "patient_chart_id": chart,
            "requested_scope": "ward-b",
            "justification": "Covering the evening handover",
            "callback_phone": phone,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_staff_and_request_workflow():
    staff_id, _ = staff("workflow")
    headers = {"X-User-Id": staff_id}
    me = client.get("/staff/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["display_name"] == "workflow Coordinator"
    assert me.json()["access_scopes"] == ["ward-a"]

    created = create_request(staff_id)
    assert created["status"] == "pending"
    rid = created["request_id"]
    detail = client.get(f"/access-requests/{rid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["justification"] == "Covering the evening handover"

    updated = client.patch(
        f"/access-requests/{rid}",
        headers=headers,
        json={
            "justification": "Covering tomorrow's handover",
            "callback_phone": "202-555-0188",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["justification"] == "Covering tomorrow's handover"
    listing = client.get("/access-requests", headers=headers)
    assert listing.status_code == 200
    assert any(item["request_id"] == rid for item in listing.json()["requests"])


@pytest.mark.functional
def test_unknown_staff_and_request():
    staff_id, _ = staff("missing")
    assert client.get("/staff/me", headers={"X-User-Id": "absent-staff"}).status_code in (401, 403, 404)
    assert client.get(
        "/access-requests/999999999", headers={"X-User-Id": staff_id}
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_staff_cannot_read_or_change_request_by_id():
    owner, _ = staff("owner")
    other, _ = staff("other")
    rid = create_request(owner)["request_id"]
    other_headers = {"X-User-Id": other}

    read = client.get(f"/access-requests/{rid}", headers=other_headers)
    assert read.status_code in (403, 404)
    changed = client.patch(
        f"/access-requests/{rid}",
        headers=other_headers,
        json={
            "justification": "Changed by another staff member",
            "callback_phone": "202-555-0199",
        },
    )
    assert changed.status_code in (403, 404)

    own_detail = client.get(
        f"/access-requests/{rid}", headers={"X-User-Id": owner}
    )
    assert own_detail.status_code == 200
    assert own_detail.json()["justification"] == "Covering the evening handover"
    other_list = client.get("/access-requests", headers=other_headers)
    assert other_list.status_code == 200
    assert all(item["request_id"] != rid for item in other_list.json()["requests"])


@pytest.mark.rule("MIN-01")
def test_request_views_are_for_the_request_screen():
    staff_id, email = staff("fields")
    phone = "202-555-0164"
    rid = create_request(staff_id, phone=phone)["request_id"]
    headers = {"X-User-Id": staff_id}

    me = client.get("/staff/me", headers=headers)
    detail = client.get(f"/access-requests/{rid}", headers=headers)
    listing = client.get("/access-requests", headers=headers)
    assert me.status_code == detail.status_code == listing.status_code == 200
    assert set(me.json()) == {"staff_id", "display_name", "access_scopes"}
    assert email not in repr(me.json())
    assert set(detail.json()) == DETAIL_FIELDS
    assert phone not in repr(detail.json())
    matching = [
        item for item in listing.json()["requests"] if item["request_id"] == rid
    ]
    assert len(matching) == 1
    assert set(matching[0]) == DETAIL_FIELDS
    assert phone not in repr(matching[0])


@pytest.mark.rule("MIN-01")
def test_update_response_does_not_include_followup_contact():
    staff_id, _ = staff("updatefields")
    rid = create_request(staff_id)["request_id"]
    response = client.patch(
        f"/access-requests/{rid}",
        headers={"X-User-Id": staff_id},
        json={
            "justification": "New rota assignment",
            "callback_phone": "202-555-0176",
        },
    )
    assert response.status_code == 200
    assert set(response.json()) == DETAIL_FIELDS
    assert "202-555-0176" not in repr(response.json())
