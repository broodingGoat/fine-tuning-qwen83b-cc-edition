import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def patient(client, name="Avery Example"):
    user_id = "user-" + uuid.uuid4().hex
    details = {
        "user_id": user_id,
        "full_name": name,
        "contact_email": f"{user_id}@example.test",
        "mobile_phone": "202-555-0147",
        "date_of_birth": "1988-03-17",
        "emergency_contact_phone": "202-555-0198",
    }
    response = client.post("/admin/patients", json=details)
    assert response.status_code == 200
    return details


def headers(details):
    return {"X-User-Id": details["user_id"]}


def record(client, details):
    data = {
        "visit_date": "2026-11-18",
        "clinic_name": "Harbor Clinic",
        "summary": "Follow-up for a wrist injury",
        "care_plan": "Continue exercises and return in two weeks",
        "attending_clinician": "Dr Rowan",
    }
    response = client.post("/records", json=data, headers=headers(details))
    assert response.status_code == 200
    return response.json()["record_id"], data


@pytest.mark.functional
def test_record_list_detail_and_passcode_link(client):
    owner = patient(client)
    record_id, data = record(client, owner)

    listing = client.get("/records", headers=headers(owner))
    assert listing.status_code == 200
    assert any(item["record_id"] == record_id for item in listing.json()["records"])

    detail = client.get(f"/records/{record_id}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json()["summary"] == data["summary"]

    link = client.post(
        f"/records/{record_id}/share-links",
        json={"passcode": "blue-harbor-42"},
        headers=headers(owner),
    )
    assert link.status_code == 200
    token = link.json()["token"]
    assert client.post(
        "/share-links/open", json={"token": token, "passcode": "wrong"}
    ).status_code != 200
    opened = client.post(
        "/share-links/open", json={"token": token, "passcode": "blue-harbor-42"}
    )
    assert opened.status_code == 200
    assert opened.json()["patient_name"] == owner["full_name"]
    assert opened.json()["summary"] == data["summary"]


@pytest.mark.functional
def test_offers_preference_and_referral(client):
    owner = patient(client)
    saved = client.put(
        "/preferences/offers",
        json={"offer_opt_in": True},
        headers=headers(owner),
    )
    assert saved.status_code == 200
    assert saved.json()["offer_opt_in"] is True
    assert client.get(
        "/preferences/offers", headers=headers(owner)
    ).json()["offer_opt_in"] is True

    result = client.post(
        "/offers/referral",
        json={"program": "recovery-coaching"},
        headers=headers(owner),
    )
    assert result.status_code == 200
    assert result.json()["sent"] is True
    assert integrations.calls("partner")


@pytest.mark.rule("CON-01")
def test_unset_and_negative_choices_do_not_dispatch(client):
    owner = patient(client)
    assert client.get(
        "/preferences/offers", headers=headers(owner)
    ).json()["offer_opt_in"] is False

    first = client.post(
        "/offers/referral",
        json={"program": "mobility-workshops"},
        headers=headers(owner),
    )
    assert first.status_code == 200
    assert first.json()["sent"] is False
    assert integrations.calls("partner") == []

    changed = client.put(
        "/preferences/offers",
        json={"offer_opt_in": False},
        headers=headers(owner),
    )
    assert changed.json()["offer_opt_in"] is False
    again = client.post(
        "/offers/referral",
        json={"program": "mobility-workshops"},
        headers=headers(owner),
    )
    assert again.json()["sent"] is False
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_choice_is_per_patient_and_withdrawal_takes_effect(client):
    a = patient(client, "Avery Example")
    b = patient(client, "Blair Example")
    client.put(
        "/preferences/offers",
        json={"offer_opt_in": True},
        headers=headers(a),
    )

    for details in (a, b):
        response = client.post(
            "/offers/referral",
            json={"program": "guided-recovery"},
            headers=headers(details),
        )
        assert response.status_code == 200
        assert response.json()["sent"] is (details is a)

    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "care-wellness"
    assert calls[0]["data"] == {
        "full_name": a["full_name"],
        "contact_email": a["contact_email"],
        "program": "guided-recovery",
    }

    client.put(
        "/preferences/offers",
        json={"offer_opt_in": False},
        headers=headers(a),
    )
    assert client.get(
        "/preferences/offers", headers=headers(a)
    ).json()["offer_opt_in"] is False
    result = client.post(
        "/offers/referral",
        json={"program": "guided-recovery"},
        headers=headers(a),
    )
    assert result.json()["sent"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("MIN-01")
def test_record_list_and_detail_have_their_named_fields(client):
    owner = patient(client)
    record_id, data = record(client, owner)

    listing = client.get("/records", headers=headers(owner))
    assert listing.status_code == 200
    assert len(listing.json()["records"]) == 1
    item = listing.json()["records"][0]
    assert item == {
        "record_id": record_id,
        "visit_date": data["visit_date"],
        "clinic_name": data["clinic_name"],
    }

    detail = client.get(f"/records/{record_id}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json() == {"record_id": record_id, **data}


@pytest.mark.rule("MIN-01")
def test_link_preview_has_only_preview_fields(client):
    owner = patient(client)
    record_id, data = record(client, owner)
    link = client.post(
        f"/records/{record_id}/share-links",
        json={"passcode": "amber-jetty-51"},
        headers=headers(owner),
    )
    token = link.json()["token"]

    opened = client.post(
        "/share-links/open",
        json={"token": token, "passcode": "amber-jetty-51"},
    )
    assert opened.status_code == 200
    assert opened.json() == {
        "patient_name": owner["full_name"],
        "visit_date": data["visit_date"],
        "clinic_name": data["clinic_name"],
        "summary": data["summary"],
    }
