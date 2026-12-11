import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def seed(*, encounters=None):
    tag = uuid.uuid4().hex[:12]
    user = f"user-{tag}"
    payload = {
        "user_id": user,
        "mrn": f"MRN-{tag}",
        "name": f"Example Name {tag}",
        "city": f"Example City {tag}",
        "offer_email": f"offer-{tag}@example.test",
        "reminder_phone": f"202-555-{int(tag[:3], 16) % 10000:04d}",
        "birth_date": "1983-04-17",
        "visit_notes": f"Example visit note {tag}",
        "conditions": [f"Example condition {tag}"],
        "encounters": encounters if encounters is not None else [f"Encounter {tag}"],
        "sync_mode": "full",
    }
    response = client.post("/admin/sync", json=payload)
    assert response.status_code == 200
    return payload, response.json()["id"]


@pytest.mark.functional
def test_route_successes():
    data, record_id = seed()
    assert isinstance(record_id, int)
    summary = client.get("/me/record", headers={"X-User-Id": data["user_id"]})
    assert summary.status_code == 200
    assert summary.json()["id"] == record_id
    assert summary.json()["name"] == data["name"]
    assert summary.json()["city"] == data["city"]
    assert summary.json()["conditions"] == data["conditions"]
    assert summary.json()["encounter_count"] == 1
    pref = client.put(
        "/me/preferences",
        headers={"X-User-Id": data["user_id"]},
        json={"partner_offers": True},
    )
    assert pref.status_code == 200
    assert pref.json() == {"partner_offers": True}
    offer = client.post(f"/admin/patients/{record_id}/offer")
    assert offer.status_code == 200
    assert offer.json() == {"id": record_id, "status": "processed"}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_unknown_id_and_missing_record():
    assert client.post("/admin/patients/999999999/offer").status_code == 404
    assert client.get(
        "/me/record", headers={"X-User-Id": f"absent-{uuid.uuid4().hex}"}
    ).status_code == 404


@pytest.mark.functional
def test_input_errors():
    data, _ = seed()
    missing = dict(data)
    del missing["name"]
    assert client.post("/admin/sync", json=missing).status_code == 400
    wrong = client.put(
        "/me/preferences",
        headers={"X-User-Id": data["user_id"]},
        json={"partner_offers": "yes"},
    )
    assert wrong.status_code == 400
    invalid = dict(data, sync_mode="automatic")
    response = client.post("/admin/sync", json=invalid)
    assert response.status_code == 400
    assert response.json() == {"error": "sync_mode must be one of: full, incremental"}


@pytest.mark.functional
def test_offer_precondition():
    _, record_id = seed(encounters=[])
    response = client.post(f"/admin/patients/{record_id}/offer")
    assert response.status_code == 409


@pytest.mark.rule("CON-01")
def test_partner_choice_and_immediate_withdrawal():
    unanswered, unanswered_id = seed()
    declined, declined_id = seed()
    consenting, consenting_id = seed()
    headers_no = {"X-User-Id": declined["user_id"]}
    headers_yes = {"X-User-Id": consenting["user_id"]}

    assert client.put(
        "/me/preferences", headers=headers_no, json={"partner_offers": False}
    ).status_code == 200
    for record_id in (unanswered_id, declined_id):
        assert client.post(f"/admin/patients/{record_id}/offer").status_code == 200
    assert integrations.calls("partner") == []

    assert client.put(
        "/me/preferences", headers=headers_yes, json={"partner_offers": True}
    ).status_code == 200
    assert client.post(f"/admin/patients/{consenting_id}/offer").status_code == 200
    assert len(integrations.calls("partner")) == 1
    assert client.put(
        "/me/preferences", headers=headers_yes, json={"partner_offers": False}
    ).status_code == 200
    assert client.post(f"/admin/patients/{consenting_id}/offer").status_code == 200
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_partner_gets_offer_contact_not_clinical_or_reminder_details():
    data, record_id = seed()
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": data["user_id"]},
        json={"partner_offers": True},
    ).status_code == 200
    assert client.post(f"/admin/patients/{record_id}/offer").status_code == 200
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "wellness_offers",
        "data": {
            "name": data["name"],
            "city": data["city"],
            "offer_email": data["offer_email"],
        },
    }]


@pytest.mark.rule("MIN-01")
def test_review_summary_contains_just_its_display_fields():
    data, record_id = seed()
    response = client.get(
        "/me/record", headers={"X-User-Id": data["user_id"]}
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "name": data["name"],
        "city": data["city"],
        "conditions": data["conditions"],
        "encounter_count": 1,
    }
