import json

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user="clinician-a"):
    return {"X-User-Id": user}


def create(user="clinician-a", **changes):
    body = {"name": "Avery Example", "dob": "1984-03-19", "intake_stage": "draft"}
    body.update(changes)
    response = client.post("/intakes", headers=headers(user), json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_create_defaults_and_all_fields():
    first = create()
    response = client.get(f"/intakes/{first}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": first, "owner_id": "clinician-a", "name": "Avery Example",
        "dob": "1984-03-19", "intake_stage": "draft",
        "medications": None, "symptom_days": 0,
    }

    second = create(
        name="Blair Example", dob="1977-11-02", intake_stage="submitted",
        medications="Example medication", symptom_days=4,
    )
    response = client.get(f"/intakes/{second}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": second, "owner_id": "clinician-a", "name": "Blair Example",
        "dob": "1977-11-02", "intake_stage": "submitted",
        "medications": "Example medication", "symptom_days": 4,
    }


@pytest.mark.functional
def test_patch_one_field_and_empty_object():
    number = create(medications="First medication", symptom_days=8)
    url = f"/intakes/{number}"
    updated = client.patch(url, headers=headers(), json={"medications": "Second medication"})
    assert updated.status_code == 200
    assert updated.json() == {
        "id": number, "owner_id": "clinician-a", "name": "Avery Example",
        "dob": "1984-03-19", "intake_stage": "draft",
        "medications": "Second medication", "symptom_days": 8,
    }
    unchanged = client.patch(url, headers=headers(), json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == updated.json()


@pytest.mark.functional
def test_child_services_total():
    number = create()
    items = [
        {"code": "condition_review", "quantity": 2},
        {"code": "medication_review", "quantity": 3},
    ]
    response = client.post(
        f"/intakes/{number}/services", headers=headers(), json={"items": items}
    )
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"id", "intake_id", "items", "total"}
    assert isinstance(data["id"], int)
    assert data["intake_id"] == number
    assert data["items"] == items
    assert data["total"] == 210


@pytest.mark.functional
def test_invalid_create_and_patch():
    for body in (
        {"name": "Avery", "intake_stage": "draft"},
        {"name": "", "dob": "1984-03-19", "intake_stage": "draft"},
        {"name": "Avery", "dob": 19840319, "intake_stage": "draft"},
        {"name": "Avery", "dob": "1984-03-19", "intake_stage": "draft",
         "symptom_days": "many"},
    ):
        assert_error(client.post("/intakes", headers=headers(), json=body), 400)

    bad_stage = client.post(
        "/intakes", headers=headers(),
        json={"name": "Avery", "dob": "1984-03-19", "intake_stage": "queued"},
    )
    assert bad_stage.status_code == 400
    assert bad_stage.json() == {"error": "intake_stage must be one of: draft, submitted"}

    number = create()
    for body in ({"name": ""}, {"symptom_days": "many"}, {"medications": 7}):
        assert_error(client.patch(f"/intakes/{number}", headers=headers(), json=body), 400)
    bad_stage = client.patch(
        f"/intakes/{number}", headers=headers(), json={"intake_stage": "queued"}
    )
    assert bad_stage.status_code == 400
    assert bad_stage.json() == {"error": "intake_stage must be one of: draft, submitted"}


@pytest.mark.functional
def test_invalid_services_and_submitted_precondition():
    number = create()
    url = f"/intakes/{number}/services"
    for body in (
        {},
        {"items": []},
        {"items": [{"code": "condition_review", "quantity": "two"}]},
        {"items": [{"code": "condition_review", "quantity": 0}]},
        {"items": [{"code": "unknown", "quantity": 1}]},
    ):
        assert_error(client.post(url, headers=headers(), json=body), 400)

    submitted = create(intake_stage="submitted")
    assert_error(client.patch(f"/intakes/{submitted}", headers=headers(), json={}), 400)
    assert_error(
        client.post(
            f"/intakes/{submitted}/services", headers=headers(),
            json={"items": [{"code": "condition_review", "quantity": 1}]},
        ), 400,
    )


@pytest.mark.functional
def test_unknown_ids():
    for response in (
        client.get("/intakes/999999999", headers=headers()),
        client.patch("/intakes/999999999", headers=headers(), json={}),
        client.post(
            "/intakes/999999999/services", headers=headers(),
            json={"items": [{"code": "condition_review", "quantity": 1}]},
        ),
    ):
        assert_error(response, 404)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_rejected_values():
    marker = "Avery.Example@example.test 555-0109 1984-03-19"
    responses = [
        client.post(
            "/intakes", headers=headers(),
            json={"name": [marker], "dob": "1984-03-19", "intake_stage": "draft"},
        ),
        client.post(
            "/intakes", headers=headers(),
            json={"name": marker, "dob": "1984-03-19", "intake_stage": "invalid"},
        ),
    ]
    number = create()
    responses.append(
        client.patch(f"/intakes/{number}", headers=headers(), json={"name": [marker]})
    )
    for response in responses:
        assert_error(response, 400)
        text = json.dumps(response.json())
        for value in ("example.test", "555-0109", "1984-03-19", "Traceback"):
            assert value not in text


@pytest.mark.rule("ACC-01")
def test_another_user_cannot_use_any_intake_id_route():
    number = create(medications="Owner-only medication")
    other = headers("clinician-b")
    responses = [
        client.get(f"/intakes/{number}", headers=other),
        client.patch(f"/intakes/{number}", headers=other, json={"symptom_days": 3}),
        client.post(
            f"/intakes/{number}/services", headers=other,
            json={"items": [{"code": "medication_review", "quantity": 1}]},
        ),
    ]
    for response in responses:
        assert_error(response, 404)
        assert "Owner-only medication" not in response.text

    owner_detail = client.get(f"/intakes/{number}", headers=headers())
    assert owner_detail.status_code == 200
    assert owner_detail.json()["symptom_days"] == 0
