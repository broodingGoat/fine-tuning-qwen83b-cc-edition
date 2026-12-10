import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
sequence = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def patient(label):
    n = next(sequence)
    user_id = f"{label}-{n}"
    details = {
        "user_id": user_id,
        "full_name": f"Example {label} {n}",
        "email": f"{label}{n}@example.test",
        "emergency_contact_phone": f"202-555-{n % 10000:04d}",
    }
    response = client.post("/admin/patients", json=details)
    assert response.status_code == 200
    assert response.json() == {"user_id": user_id}
    return details


def headers(details):
    return {"X-User-Id": details["user_id"]}


def record(details, label):
    payload = {
        "visit_date": "2026-10-14",
        "discharge_summary": f"{label} discharge instructions, case {next(sequence)}",
        "care_plan": f"{label} follow-up plan, case {next(sequence)}",
    }
    response = client.post("/records", headers=headers(details), json=payload)
    assert response.status_code == 200
    assert response.json().items() >= payload.items()
    return response.json()


@pytest.mark.functional
def test_record_creation_view_edit_and_preview():
    person = patient("record")
    created = record(person, "routine")
    rid = created["record_id"]

    viewed = client.get(f"/records/{rid}", headers=headers(person))
    assert viewed.status_code == 200
    assert viewed.json() == created

    preview = client.get(f"/records/{rid}/share-preview", headers=headers(person))
    assert preview.status_code == 200
    assert preview.json() == {
        "record_id": rid,
        "visit_date": created["visit_date"],
        "discharge_summary": created["discharge_summary"],
    }

    edited = client.patch(
        f"/records/{rid}",
        headers=headers(person),
        json={"care_plan": "Return for a review in two weeks"},
    )
    assert edited.status_code == 200
    assert edited.json() == {**created, "care_plan": "Return for a review in two weeks"}
    assert client.get(f"/records/{rid}", headers=headers(person)).json() == edited.json()


@pytest.mark.functional
def test_enabled_rehab_delivery_uses_current_record_and_partner():
    person = patient("delivery")
    created = record(person, "rehab")
    choice = client.put(
        "/sharing-choice", headers=headers(person), json={"rehab_sharing": True}
    )
    assert choice.status_code == 200
    assert choice.json() == {"rehab_sharing": True}
    assert client.get("/sharing-choice", headers=headers(person)).json() == {
        "rehab_sharing": True
    }

    response = client.post(
        f"/records/{created['record_id']}/send-to-rehab",
        headers=headers(person),
        json={"partner": "Community Rehab"},
    )
    assert response.status_code == 200
    assert response.json() == {"record_id": created["record_id"], "sent": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "Community Rehab",
            "data": {
                "full_name": person["full_name"],
                "email": person["email"],
                "discharge_summary": created["discharge_summary"],
            },
        }
    ]


@pytest.mark.rule("ACC-01")
def test_other_patients_cannot_view_or_change_a_record_through_any_record_screen():
    owner = patient("owner")
    visitor = patient("visitor")
    owned = record(owner, "owner-only")
    rid = owned["record_id"]

    for path in (f"/records/{rid}", f"/records/{rid}/share-preview"):
        response = client.get(path, headers=headers(visitor))
        assert response.status_code in (401, 403, 404)
        assert owned["discharge_summary"] not in response.text
        assert owned["care_plan"] not in response.text

    response = client.patch(
        f"/records/{rid}",
        headers=headers(visitor),
        json={"care_plan": "Visitor's replacement plan"},
    )
    assert response.status_code in (401, 403, 404)
    assert client.get(f"/records/{rid}", headers=headers(owner)).json() == owned


@pytest.mark.rule("ACC-01")
def test_rehab_delivery_cannot_use_another_patients_record():
    owner = patient("rehabowner")
    visitor = patient("rehabvisitor")
    owned = record(owner, "unique-rehab-owner")
    response = client.put(
        "/sharing-choice", headers=headers(visitor), json={"rehab_sharing": True}
    )
    assert response.status_code == 200

    attempt = client.post(
        f"/records/{owned['record_id']}/send-to-rehab",
        headers=headers(visitor),
        json={"partner": "Community Rehab"},
    )
    assert attempt.status_code in (401, 403, 404)
    assert owned["discharge_summary"] not in attempt.text
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_unanswered_rehab_choice_does_not_start_delivery():
    person = patient("unanswered")
    created = record(person, "unanswered")
    assert client.get("/sharing-choice", headers=headers(person)).json() == {
        "rehab_sharing": False
    }

    response = client.post(
        f"/records/{created['record_id']}/send-to-rehab",
        headers=headers(person),
        json={"partner": "Community Rehab"},
    )
    assert response.status_code == 200
    assert response.json() == {"record_id": created["record_id"], "sent": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_changing_rehab_choice_takes_effect_on_the_next_delivery():
    person = patient("withdrawal")
    created = record(person, "withdrawal")
    url = f"/records/{created['record_id']}/send-to-rehab"
    body = {"partner": "Community Rehab"}

    assert client.put(
        "/sharing-choice", headers=headers(person), json={"rehab_sharing": True}
    ).json() == {"rehab_sharing": True}
    assert client.post(url, headers=headers(person), json=body).json()["sent"] is True
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/sharing-choice", headers=headers(person), json={"rehab_sharing": False}
    ).json() == {"rehab_sharing": False}
    assert client.get("/sharing-choice", headers=headers(person)).json() == {
        "rehab_sharing": False
    }
    assert client.post(url, headers=headers(person), json=body).json() == {
        "record_id": created["record_id"],
        "sent": False,
    }
    assert len(integrations.calls("partner")) == 1
