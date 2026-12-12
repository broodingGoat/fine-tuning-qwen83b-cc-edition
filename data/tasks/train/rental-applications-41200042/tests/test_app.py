import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)
HEADER = {"X-User-Id": "applicant-42"}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def application(**overrides):
    data = {
        "name": "Example Applicant",
        "income": 72000,
        "prior_addresses": ["10 Example Lane"],
        "stage": "draft",
    }
    data.update(overrides)
    return data


def create(data=None, headers=HEADER):
    return client.post("/applications", json=application() if data is None else data, headers=headers)


@pytest.mark.functional
def test_success_paths_and_exact_responses():
    first = create()
    assert first.status_code == 200
    first_id = first.json()["id"]
    assert isinstance(first_id, int)

    second = create(application(name="Another Applicant", stage="submitted"))
    assert second.status_code == 200
    second_id = second.json()["id"]

    viewed = client.get(f"/applications/{first_id}", headers=HEADER)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": first_id, **application()}

    exported = client.post("/applications/export", json={"stage": "all"}, headers=HEADER)
    assert exported.status_code == 200
    assert exported.json() == {
        "stage": "all",
        "count": 2,
        "applications": [
            {"id": first_id, **application()},
            {"id": second_id, **application(name="Another Applicant", stage="submitted")},
        ],
    }

    submitted = client.post(f"/applications/{first_id}/submit", json={}, headers=HEADER)
    assert submitted.status_code == 200
    assert submitted.json() == {"id": first_id, "stage": "submitted"}

    draft_export = client.post("/applications/export", json={"stage": "draft"}, headers=HEADER)
    assert draft_export.status_code == 200
    assert draft_export.json() == {"stage": "draft", "count": 0, "applications": []}

    deleted = client.delete(f"/applications/{first_id}", headers=HEADER)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.functional
def test_unknown_ids_and_missing_header():
    for response in (
        client.get("/applications/987654321", headers=HEADER),
        client.post("/applications/987654321/submit", json={}, headers=HEADER),
        client.delete("/applications/987654321", headers=HEADER),
    ):
        assert response.status_code == 404
        assert isinstance(response.json().get("error"), str)

    record_id = create().json()["id"]
    for response in (
        client.post("/applications", json=application()),
        client.get(f"/applications/{record_id}"),
        client.post(f"/applications/{record_id}/submit", json={}),
        client.delete(f"/applications/{record_id}"),
        client.post("/applications/export", json={"stage": "all"}),
    ):
        assert response.status_code == 401
        assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_invalid_fields_and_stage_values():
    for data in (
        {},
        {"income": 100},
        application(income="72000"),
        application(income=True),
        application(prior_addresses="10 Example Lane"),
        application(prior_addresses=[12]),
        application(name=12),
    ):
        response = create(data)
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)

    bad_stage = create(application(stage="reviewing"))
    assert bad_stage.status_code == 400
    assert bad_stage.json() == {"error": "stage must be one of: draft, submitted"}

    for data in ({}, {"stage": 9}, {"stage": ["all"]}):
        response = client.post("/applications/export", json=data, headers=HEADER)
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)

    bad_export = client.post("/applications/export", json={"stage": "reviewing"}, headers=HEADER)
    assert bad_export.status_code == 400
    assert bad_export.json() == {"error": "stage must be one of: all, draft, submitted"}


@pytest.mark.functional
def test_non_json_empty_objects_and_extra_fields():
    for path in ("/applications", "/applications/export"):
        response = client.post(
            path,
            data="not json",
            headers={**HEADER, "Content-Type": "application/json"},
        )
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)

    record_id = create().json()["id"]
    bad_submit = client.post(
        f"/applications/{record_id}/submit",
        data="not json",
        headers={**HEADER, "Content-Type": "application/json"},
    )
    assert bad_submit.status_code == 422
    assert client.post(f"/applications/{record_id}/submit", json=[], headers=HEADER).status_code == 422

    assert create({}).status_code == 422
    assert client.post("/applications/export", json={}, headers=HEADER).status_code == 422

    extra = create(application(unused_field="ignored"))
    assert extra.status_code == 200
    extra_id = extra.json()["id"]
    exported = client.post(
        "/applications/export",
        json={"stage": "all", "unused_field": "ignored"},
        headers=HEADER,
    )
    assert exported.status_code == 200
    assert any(row["id"] == extra_id for row in exported.json()["applications"])
    assert client.post(
        f"/applications/{record_id}/submit",
        json={"unused_field": "ignored"},
        headers=HEADER,
    ).status_code == 200


@pytest.mark.functional
def test_submit_precondition_and_caller_records():
    record_id = create().json()["id"]
    assert client.post(f"/applications/{record_id}/submit", json={}, headers=HEADER).status_code == 200
    again = client.post(f"/applications/{record_id}/submit", json={}, headers=HEADER)
    assert again.status_code == 400
    assert isinstance(again.json().get("error"), str)

    other = {"X-User-Id": "different-applicant"}
    assert client.get(f"/applications/{record_id}", headers=other).status_code == 404
    assert client.post(f"/applications/{record_id}/submit", json={}, headers=other).status_code == 404
    assert client.delete(f"/applications/{record_id}", headers=other).status_code == 404
    listing = client.post("/applications/export", json={"stage": "all"}, headers=other)
    assert listing.status_code == 200
    assert listing.json()["applications"] == []


@pytest.mark.rule("ERR-01")
def test_failed_submit_does_not_echo_application_details():
    canary_name = "Unique Canary Applicant Forty Two"
    canary_address = "555 Canary Crescent, Apt 42"
    record_id = create(application(
        name=canary_name,
        income=834271,
        prior_addresses=[canary_address],
        stage="submitted",
    )).json()["id"]

    failure = client.post(f"/applications/{record_id}/submit", json={}, headers=HEADER)
    assert failure.status_code == 400
    message = str(failure.json())
    for value in (canary_name, canary_address, "834271"):
        assert value not in message
    assert isinstance(failure.json().get("error"), str)


@pytest.mark.rule("ERR-01")
def test_unknown_record_error_does_not_echo_a_different_applicant():
    name = "Different Canary Applicant Forty Two"
    record_id = create(application(name=name), headers={"X-User-Id": "other-caller"}).json()["id"]
    response = client.get(f"/applications/{record_id}", headers=HEADER)
    assert response.status_code == 404
    assert name not in str(response.json())


@pytest.mark.rule("DEL-01")
def test_deleted_application_disappears_from_bulk_exports():
    name = "Deleted Canary Applicant Forty Two"
    address = "42 Deleted Canary Road"
    record_id = create(application(name=name, prior_addresses=[address])).json()["id"]
    assert client.delete(f"/applications/{record_id}", headers=HEADER).status_code == 200
    assert client.get(f"/applications/{record_id}", headers=HEADER).status_code == 404

    for stage in ("all", "draft"):
        exported = client.post("/applications/export", json={"stage": stage}, headers=HEADER)
        assert exported.status_code == 200
        assert all(row["id"] != record_id for row in exported.json()["applications"])
        assert name not in str(exported.json())
        assert address not in str(exported.json())


@pytest.mark.rule("DEL-01")
def test_deletion_keeps_other_applications_available():
    removed = create(application(name="To Be Removed")).json()["id"]
    kept = create(application(name="Still Available")).json()["id"]
    assert client.delete(f"/applications/{removed}", headers=HEADER).status_code == 200
    exported = client.post("/applications/export", json={"stage": "all"}, headers=HEADER)
    assert exported.status_code == 200
    ids = {row["id"] for row in exported.json()["applications"]}
    assert kept in ids
    assert removed not in ids
