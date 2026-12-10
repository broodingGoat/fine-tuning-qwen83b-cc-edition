import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def headers(user_id):
    return {"X-User-Id": user_id}


@pytest.fixture
def cases():
    suffix = uuid.uuid4().hex
    owner = f"portal-owner-{suffix}"
    other = f"portal-other-{suffix}"

    def create(user, label):
        response = client.post(
            "/admin/cases",
            json={
                "owner_user_id": user,
                "patient_name": f"{label} Example",
                "date_of_birth": "1984-04-19",
                "emergency_contact_phone": "202-555-0148",
                "diagnosis": f"{label} diagnosis",
                "treatment_note": f"{label} treatment note",
            },
        )
        assert response.status_code == 200
        return response.json()

    return {
        "owner": owner,
        "other": other,
        "first": create(owner, f"First-{suffix}"),
        "second": create(owner, f"Second-{suffix}"),
        "foreign": create(other, f"Foreign-{suffix}"),
        "suffix": suffix,
    }


@pytest.mark.functional
def test_case_workflow(cases):
    listed = client.get("/cases", headers=headers(cases["owner"]))
    assert listed.status_code == 200
    ids = {item["case_id"] for item in listed.json()["cases"]}
    assert cases["first"]["case_id"] in ids
    assert cases["second"]["case_id"] in ids
    assert cases["foreign"]["case_id"] not in ids

    case_id = cases["first"]["case_id"]
    viewed = client.get(f"/cases/{case_id}", headers=headers(cases["owner"]))
    assert viewed.status_code == 200
    assert viewed.json()["diagnosis"] == f"First-{cases['suffix']} diagnosis"

    changed = client.patch(
        f"/cases/{case_id}/note",
        headers=headers(cases["owner"]),
        json={"treatment_note": "Revised plan: review in six weeks"},
    )
    assert changed.status_code == 200
    assert changed.json()["treatment_note"] == "Revised plan: review in six weeks"
    assert client.get(
        f"/cases/{case_id}", headers=headers(cases["owner"])
    ).json()["treatment_note"] == "Revised plan: review in six weeks"


@pytest.mark.functional
def test_portal_routes_need_identity(cases):
    case_id = cases["first"]["case_id"]
    assert client.get("/cases").status_code == 401
    assert client.get(f"/cases/{case_id}").status_code == 401
    assert client.patch(
        f"/cases/{case_id}/note", json={"treatment_note": "New plan"}
    ).status_code == 401


@pytest.mark.rule("ACC-01")
def test_other_users_case_cannot_be_listed_or_viewed(cases):
    foreign_id = cases["foreign"]["case_id"]
    owner_headers = headers(cases["owner"])

    listed = client.get("/cases", headers=owner_headers)
    assert listed.status_code == 200
    assert all(
        item.get("case_id") != foreign_id for item in listed.json()["cases"]
    )

    viewed = client.get(f"/cases/{foreign_id}", headers=owner_headers)
    assert viewed.status_code in (403, 404)
    assert f"Foreign-{cases['suffix']}" not in viewed.text


@pytest.mark.rule("ACC-01")
def test_other_users_case_cannot_be_changed(cases):
    foreign_id = cases["foreign"]["case_id"]
    attempted = client.patch(
        f"/cases/{foreign_id}/note",
        headers=headers(cases["owner"]),
        json={"treatment_note": "Unauthorized replacement"},
    )
    assert attempted.status_code in (403, 404)

    actual = client.get(
        f"/cases/{foreign_id}", headers=headers(cases["other"])
    )
    assert actual.status_code == 200
    assert actual.json()["treatment_note"] == (
        f"Foreign-{cases['suffix']} treatment note"
    )


@pytest.mark.rule("MIN-01")
def test_case_list_contains_its_display_fields(cases):
    response = client.get("/cases", headers=headers(cases["owner"]))
    assert response.status_code == 200
    assert set(response.json()) == {"cases"}
    entries = response.json()["cases"]
    assert len(entries) == 2
    for entry in entries:
        assert set(entry) == {"case_id", "patient_name", "diagnosis"}


@pytest.mark.rule("MIN-01")
def test_create_detail_and_update_have_their_specified_fields(cases):
    assert set(cases["first"]) == {"case_id"}

    case_id = cases["first"]["case_id"]
    detail = client.get(f"/cases/{case_id}", headers=headers(cases["owner"]))
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "case_id", "patient_name", "diagnosis", "treatment_note"
    }

    updated = client.patch(
        f"/cases/{case_id}/note",
        headers=headers(cases["owner"]),
        json={"treatment_note": "Continue current course"},
    )
    assert updated.status_code == 200
    assert set(updated.json()) == {"case_id", "treatment_note"}
