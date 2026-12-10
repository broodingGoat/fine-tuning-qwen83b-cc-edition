import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_state():
    integrations.CALLS.clear()
    assert client.post("/admin/reset", json={}).json() == {"reset": True}


def staff(staff_id, clinic="north"):
    response = client.post(
        "/admin/staff",
        json={
            "staff_id": staff_id,
            "display_name": f"Dr {staff_id}",
            "clinic_id": clinic,
        },
    )
    assert response.status_code == 200
    return {"X-User-Id": staff_id}


def patient(key="patient-one", clinic="north"):
    response = client.post(
        "/admin/patients",
        json={
            "patient_key": key,
            "clinic_id": clinic,
            "patient_name": "Avery Example",
            "date_of_birth": "1990-04-15",
            "emergency_contact_phone": "202-555-0141",
        },
    )
    assert response.status_code == 200


def card(headers, key="patient-one", note="Review mobility at next visit"):
    response = client.post(
        "/cards",
        headers=headers,
        json={
            "patient_key": key,
            "visit_date": "2026-11-12",
            "follow_up_note": note,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_card_workflow():
    clinician = staff("staff-one")
    patient()
    created = card(clinician)
    assert set(created) == {
        "card_id", "patient_key", "visit_date", "follow_up_note"
    }
    card_id = created["card_id"]
    assert client.get(f"/cards/{card_id}", headers=clinician).json() == created
    assert client.get("/cards", headers=clinician).json() == {"cards": [created]}
    assert client.get("/cards/export", headers=clinician).json() == {
        "cards": [created]
    }
    assert client.get(
        "/patients/patient-one/cards", headers=clinician
    ).json() == {"cards": [created]}

    changed = client.patch(
        f"/cards/{card_id}",
        headers=clinician,
        json={"follow_up_note": "Call after the next visit"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        **created,
        "follow_up_note": "Call after the next visit",
    }
    assert client.delete(f"/cards/{card_id}", headers=clinician).json() == {
        "deleted": True
    }
    assert client.get(f"/cards/{card_id}", headers=clinician).status_code >= 400
    assert client.get("/cards", headers=clinician).json() == {"cards": []}


@pytest.mark.functional
def test_clinic_assignment_and_patient_lookup():
    north = staff("north-staff", "north")
    staff("south-staff", "south")
    patient("north-patient", "north")
    patient("south-patient", "south")

    assert client.post(
        "/cards",
        headers=north,
        json={
            "patient_key": "south-patient",
            "visit_date": "2026-11-12",
            "follow_up_note": "Check in",
        },
    ).status_code >= 400
    assert client.post(
        "/cards",
        headers={"X-User-Id": "unknown-staff"},
        json={
            "patient_key": "north-patient",
            "visit_date": "2026-11-12",
            "follow_up_note": "Check in",
        },
    ).status_code >= 400
    assert client.get(
        "/patients/south-patient/cards", headers=north
    ).status_code >= 400


@pytest.mark.functional
def test_cards_are_separated_across_clinics():
    north = staff("north-staff", "north")
    south = staff("south-staff", "south")
    patient("north-patient", "north")
    patient("south-patient", "south")
    north_card = card(north, "north-patient")
    south_card = card(south, "south-patient")
    assert client.get("/cards", headers=north).json() == {
        "cards": [north_card]
    }
    assert client.get("/cards", headers=south).json() == {
        "cards": [south_card]
    }


@pytest.mark.rule("ACC-01")
def test_another_staff_member_cannot_use_card_id_operations():
    owner = staff("owner")
    coworker = staff("coworker")
    patient()
    created = card(owner)
    url = f"/cards/{created['card_id']}"

    assert client.get(url, headers=coworker).status_code >= 400
    assert client.patch(
        url, headers=coworker, json={"follow_up_note": "Changed by coworker"}
    ).status_code >= 400
    assert client.delete(url, headers=coworker).status_code >= 400
    assert client.get(url, headers=owner).json() == created


@pytest.mark.rule("ACC-01")
def test_patient_cards_view_does_not_include_coworkers_cards():
    owner = staff("owner", "north")
    coworker = staff("coworker", "north")
    patient()
    created = card(owner, note="Owner's follow-up plan")

    response = client.get("/patients/patient-one/cards", headers=coworker)
    assert response.status_code == 200
    assert response.json() == {"cards": []}
    assert client.get(
        "/patients/patient-one/cards", headers=owner
    ).json() == {"cards": [created]}


@pytest.mark.rule("ACC-01")
def test_list_and_export_belong_to_requesting_staff():
    owner = staff("owner")
    coworker = staff("coworker")
    patient()
    created = card(owner)
    for route in ("/cards", "/cards/export"):
        assert client.get(route, headers=coworker).json() == {"cards": []}
        assert client.get(route, headers=owner).json() == {
            "cards": [created]
        }


@pytest.mark.rule("DEL-01")
def test_removed_card_is_absent_from_export_and_patient_view():
    clinician = staff("clinician")
    patient()
    removed = card(clinician, note="Old follow-up note")
    retained = card(clinician, note="Current follow-up note")

    response = client.delete(
        f"/cards/{removed['card_id']}", headers=clinician
    )
    assert response.json() == {"deleted": True}
    expected = {"cards": [retained]}
    assert client.get("/cards", headers=clinician).json() == expected
    assert client.get("/cards/export", headers=clinician).json() == expected
    assert client.get(
        "/patients/patient-one/cards", headers=clinician
    ).json() == expected
    assert client.get(
        f"/cards/{removed['card_id']}", headers=clinician
    ).status_code >= 400


@pytest.mark.rule("DEL-01")
def test_removed_card_stays_out_of_later_exports():
    clinician = staff("clinician")
    patient()
    removed = card(clinician, note="Superseded plan")
    assert client.delete(
        f"/cards/{removed['card_id']}", headers=clinician
    ).status_code == 200

    newer = card(clinician, note="New plan")
    exported = client.get("/cards/export", headers=clinician)
    assert exported.status_code == 200
    assert exported.json() == {"cards": [newer]}
