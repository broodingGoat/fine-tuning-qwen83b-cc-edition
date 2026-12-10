import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def seeded():
    integrations.CALLS.clear()
    client = TestClient(app)
    tag = uuid.uuid4().hex[:10]
    org_a = f"clinic_{tag}_a"
    org_b = f"clinic_{tag}_b"
    clinicians = {
        "a": f"clinician_{tag}_a",
        "b": f"clinician_{tag}_b",
        "c": f"clinician_{tag}_c",
    }

    for key, org in (("a", org_a), ("b", org_a), ("c", org_b)):
        response = client.post(
            "/admin/clinicians",
            json={"clinician_id": clinicians[key], "organization_id": org},
        )
        assert response.status_code in (200, 201)

    patients = {
        "a": {
            "organization_id": org_a,
            "assigned_clinician_id": clinicians["a"],
            "patient_name": f"Example Ada {tag}",
            "city": "Northport",
            "contact_email": f"ada-{tag}@example.test",
            "emergency_contact_phone": "202-555-0111",
            "birth_date": "1981-03-04",
            "visit_reason": f"Follow-up {tag} A",
            "clinical_note": f"Intake note {tag} A: check mobility",
        },
        "b": {
            "organization_id": org_a,
            "assigned_clinician_id": clinicians["b"],
            "patient_name": f"Example Ben {tag}",
            "city": "Westhaven",
            "contact_email": f"ben-{tag}@example.test",
            "emergency_contact_phone": "202-555-0122",
            "birth_date": "1973-08-09",
            "visit_reason": f"Consultation {tag} B",
            "clinical_note": f"Intake note {tag} B: review results",
        },
        "c": {
            "organization_id": org_b,
            "assigned_clinician_id": clinicians["c"],
            "patient_name": f"Example Cy {tag}",
            "city": "Eastfield",
            "contact_email": f"cy-{tag}@example.test",
            "emergency_contact_phone": "202-555-0133",
            "birth_date": "1990-11-12",
            "visit_reason": f"Assessment {tag} C",
            "clinical_note": f"Intake note {tag} C: discuss symptoms",
        },
    }
    ids = {}
    for key, payload in patients.items():
        response = client.post("/admin/intakes", json=payload)
        assert response.status_code in (200, 201)
        ids[key] = response.json()["intake_id"]

    def headers(key):
        return {"X-User-Id": clinicians[key]}

    return client, patients, ids, headers


@pytest.mark.functional
def test_create_queue_and_intake_detail(seeded):
    client, patients, ids, headers = seeded

    queue = client.get("/intakes", headers=headers("a"))
    assert queue.status_code == 200
    entry = next(
        item for item in queue.json()["items"] if item["intake_id"] == ids["a"]
    )
    assert entry["patient_name"] == patients["a"]["patient_name"]
    assert entry["city"] == patients["a"]["city"]

    detail = client.get(f"/intakes/{ids['a']}", headers=headers("a"))
    assert detail.status_code == 200
    for field in (
        "organization_id",
        "patient_name",
        "city",
        "contact_email",
        "emergency_contact_phone",
        "birth_date",
        "visit_reason",
        "clinical_note",
    ):
        assert detail.json()[field] == patients["a"][field]
    assert detail.json()["intake_id"] == ids["a"]


@pytest.mark.functional
def test_assigned_clinician_can_update_intake(seeded):
    client, _, ids, headers = seeded
    changes = {
        "visit_reason": "Updated follow-up",
        "clinical_note": "Updated assessment after discussion",
    }
    response = client.patch(
        f"/intakes/{ids['a']}", headers=headers("a"), json=changes
    )
    assert response.status_code == 200
    assert response.json() == {"intake_id": ids["a"], **changes}

    detail = client.get(f"/intakes/{ids['a']}", headers=headers("a"))
    assert detail.status_code == 200
    for field, value in changes.items():
        assert detail.json()[field] == value


@pytest.mark.rule("ACC-01")
def test_other_clinicians_intakes_are_not_reachable_by_id(seeded):
    client, patients, ids, headers = seeded
    queue = client.get("/intakes", headers=headers("a"))
    assert queue.status_code == 200
    queued_ids = {item["intake_id"] for item in queue.json()["items"]}
    assert ids["b"] not in queued_ids
    assert ids["c"] not in queued_ids

    for key in ("b", "c"):
        detail = client.get(f"/intakes/{ids[key]}", headers=headers("a"))
        assert detail.status_code in (401, 403, 404)
        for field in ("contact_email", "emergency_contact_phone", "clinical_note"):
            assert patients[key][field] not in detail.text

        attempted = client.patch(
            f"/intakes/{ids[key]}",
            headers=headers("a"),
            json={
                "visit_reason": "Unauthorized change",
                "clinical_note": "Unauthorized replacement",
            },
        )
        assert attempted.status_code in (401, 403, 404)
        original = client.get(f"/intakes/{ids[key]}", headers=headers(key))
        assert original.status_code == 200
        assert original.json()["clinical_note"] == patients[key]["clinical_note"]


@pytest.mark.rule("MIN-01")
def test_work_queue_contains_summary_fields_not_intake_details(seeded):
    client, patients, ids, headers = seeded
    response = client.get("/intakes", headers=headers("a"))
    assert response.status_code == 200

    entry = next(
        item for item in response.json()["items"] if item["intake_id"] == ids["a"]
    )
    assert set(entry) == {"intake_id", "patient_name", "city"}
    for field in (
        "contact_email",
        "emergency_contact_phone",
        "birth_date",
        "visit_reason",
        "clinical_note",
    ):
        assert patients["a"][field] not in response.text
