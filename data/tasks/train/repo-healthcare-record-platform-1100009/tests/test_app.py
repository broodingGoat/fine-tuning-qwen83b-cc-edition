import itertools
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
numbers = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def make_record():
    n = next(numbers)
    tag = uuid.uuid4().hex[:10]
    fields = {
        "owner_user_id": f"user-{tag}",
        "full_name": f"Mira {tag} Vale",
        "city": f"Northfield-{tag}",
        "birth_date": "1974-08-19",
        "mobile_phone": f"555-010-{n:04d}",
        "emergency_contact_phone": f"555-020-{n:04d}",
        "dietary_needs": f"Sesame-free meals {tag}",
        "care_notes": f"Uses the blue walking frame {tag}",
    }
    response = client.post("/admin/records", json=fields)
    assert response.status_code == 200
    return fields, response.json()["record_id"]


def as_user(owner):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_create_view_and_contact_change():
    fields, rid = make_record()
    headers = as_user(fields["owner_user_id"])

    detail = client.get(f"/records/{rid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["care_notes"] == fields["care_notes"]

    new_contact = {
        "city": "East Haven",
        "mobile_phone": "555-030-4444",
        "emergency_contact_phone": "555-040-4444",
    }
    changed = client.patch(f"/records/{rid}/contact", headers=headers, json=new_contact)
    assert changed.status_code == 200
    assert changed.json() == {"record_id": rid, **new_contact}
    assert client.get(f"/records/{rid}", headers=headers).json()["mobile_phone"] == "555-030-4444"


@pytest.mark.functional
def test_update_alert_dashboard_and_staff_register():
    fields, rid = make_record()
    note = "Care team reviewed walking support."
    response = client.post(
        f"/records/{rid}/updates",
        headers=as_user(fields["owner_user_id"]),
        json={"update_text": note},
    )
    assert response.status_code == 200
    update = response.json()
    assert update["record_id"] == rid
    assert update["update_text"] == note

    listed = client.get(f"/records/{rid}/updates", headers=as_user(fields["owner_user_id"]))
    assert listed.json() == {
        "updates": [{"update_id": update["update_id"], "update_text": note}]
    }
    staff = client.get("/admin/records")
    assert staff.status_code == 200
    entry = next(r for r in staff.json()["records"] if r["record_id"] == rid)
    assert entry["owner_user_id"] == fields["owner_user_id"]
    assert entry["updates"] == listed.json()["updates"]

    assert len(integrations.calls("sms")) == 1
    assert integrations.calls("sms")[0]["phone"] == fields["mobile_phone"]
    assert len(integrations.calls("analytics")) == 1
    assert integrations.calls("analytics")[0]["event"] == "care_update_added"
    assert integrations.calls("analytics")[0]["properties"]["count"] == 1


@pytest.mark.functional
def test_owner_can_remove_record_and_updates():
    fields, rid = make_record()
    headers = as_user(fields["owner_user_id"])
    assert client.post(
        f"/records/{rid}/updates", headers=headers, json={"update_text": "A brief check-in"}
    ).status_code == 200
    response = client.delete(f"/records/{rid}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert rid not in [r["record_id"] for r in client.get("/records", headers=headers).json()["records"]]
    assert rid not in [r["record_id"] for r in client.get("/admin/records").json()["records"]]


@pytest.mark.rule("ACC-01")
def test_record_ids_do_not_grant_access_to_another_users_routes():
    victim, rid = make_record()
    other, other_id = make_record()
    owner_headers = as_user(victim["owner_user_id"])
    stranger_headers = as_user(other["owner_user_id"])
    note = f"Walking assessment {uuid.uuid4().hex}"
    added = client.post(
        f"/records/{rid}/updates", headers=owner_headers, json={"update_text": note}
    )
    assert added.status_code == 200

    summaries = client.get("/records", headers=stranger_headers)
    assert summaries.status_code == 200
    assert {r["record_id"] for r in summaries.json()["records"]} == {other_id}

    attempts = [
        client.get(f"/records/{rid}", headers=stranger_headers),
        client.get(f"/records/{rid}/updates", headers=stranger_headers),
        client.patch(
            f"/records/{rid}/contact",
            headers=stranger_headers,
            json={
                "city": "Changed City",
                "mobile_phone": "555-030-9999",
                "emergency_contact_phone": "555-040-9999",
            },
        ),
        client.post(
            f"/records/{rid}/updates",
            headers=stranger_headers,
            json={"update_text": "Unrequested change"},
        ),
        client.delete(f"/records/{rid}", headers=stranger_headers),
    ]
    for response in attempts:
        assert response.status_code in (403, 404)
        assert victim["care_notes"] not in response.text
        assert note not in response.text

    still_there = client.get(f"/records/{rid}", headers=owner_headers)
    assert still_there.status_code == 200
    assert still_there.json()["city"] == victim["city"]
    updates = client.get(f"/records/{rid}/updates", headers=owner_headers).json()["updates"]
    assert [item["update_text"] for item in updates] == [note]


@pytest.mark.rule("MIN-01")
def test_summary_and_update_listing_have_their_screen_fields():
    fields, rid = make_record()
    headers = as_user(fields["owner_user_id"])
    summaries = client.get("/records", headers=headers)
    assert summaries.status_code == 200
    summary = next(r for r in summaries.json()["records"] if r["record_id"] == rid)
    assert summary == {
        "record_id": rid,
        "full_name": fields["full_name"],
        "city": fields["city"],
    }

    added = client.post(
        f"/records/{rid}/updates",
        headers=headers,
        json={"update_text": "Plan reviewed"},
    )
    assert added.status_code == 200
    listing = client.get(f"/records/{rid}/updates", headers=headers)
    assert listing.status_code == 200
    assert listing.json() == {
        "updates": [{"update_id": added.json()["update_id"], "update_text": "Plan reviewed"}]
    }


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_workflow_fields():
    fields, rid = make_record()
    note = f"Adjust support plan after review {uuid.uuid4().hex}"
    response = client.post(
        f"/records/{rid}/updates",
        headers=as_user(fields["owner_user_id"]),
        json={"update_text": note},
    )
    assert response.status_code == 200

    sms = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert len(sms) == len(analytics) == 1
    assert sms[0]["phone"] == fields["mobile_phone"]
    assert analytics[0]["event"] == "care_update_added"
    assert analytics[0]["properties"]["count"] == 1

    alert_text = sms[0]["text"]
    dashboard_data = integrations.flat(analytics[0])
    for value in (
        note,
        fields["full_name"],
        fields["birth_date"],
        fields["emergency_contact_phone"],
        fields["dietary_needs"],
        fields["care_notes"],
    ):
        assert value not in alert_text
        assert value not in dashboard_data
    assert fields["mobile_phone"] not in dashboard_data
    assert not integrations.calls("email")
    assert not integrations.calls("partner")
