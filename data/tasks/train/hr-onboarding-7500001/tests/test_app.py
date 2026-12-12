import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


client = TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def new_form(user, **changes):
    data = {
        "legal_name": "Avery Example",
        "taxpayer_id": "999-11-1234",
        "mailing_address": "14 Sample Lane",
    }
    data.update(changes)
    response = client.post("/onboardings", json=data, headers=headers(user))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"]


@pytest.mark.functional
def test_defaults_and_every_route():
    record_id = new_form("defaults-user")
    url = f"/onboardings/{record_id}"

    read = client.get(url, headers=headers("defaults-user"))
    assert read.status_code == 200
    assert read.json() == {
        "id": record_id,
        "legal_name": "Avery Example",
        "taxpayer_id": "999-11-1234",
        "mailing_address": "14 Sample Lane",
        "bank_account": None,
        "orientation_days": 0,
        "onboarding_status": "draft",
    }

    one_field = client.patch(
        url, json={"orientation_days": 3}, headers=headers("defaults-user")
    )
    assert one_field.status_code == 200
    expected = {**read.json(), "orientation_days": 3}
    assert one_field.json() == expected

    empty = client.patch(url, json={}, headers=headers("defaults-user"))
    assert empty.status_code == 200
    assert empty.json() == expected

    parts = client.post(
        f"{url}/parts-requests",
        json={"items": [
            {"part_code": "LAPTOP-STAND", "quantity": 2},
            {"part_code": "BADGE-CLIP", "quantity": 3},
        ]},
        headers=headers("defaults-user"),
    )
    assert parts.status_code == 200
    assert set(parts.json()) == {"id", "onboarding_id", "total_units"}
    assert isinstance(parts.json()["id"], int)
    assert parts.json()["onboarding_id"] == record_id
    assert parts.json()["total_units"] == 5


@pytest.mark.functional
def test_all_create_fields_and_submitted_precondition():
    record_id = new_form(
        "all-fields-user", bank_account="000123450987", orientation_days=4
    )
    url = f"/onboardings/{record_id}"
    read = client.get(url, headers=headers("all-fields-user"))
    assert read.status_code == 200
    assert read.json()["bank_account"] == "000123450987"
    assert read.json()["orientation_days"] == 4

    submitted = client.patch(
        url, json={"onboarding_status": "submitted"},
        headers=headers("all-fields-user"),
    )
    assert submitted.status_code == 200
    assert submitted.json() == {**read.json(), "onboarding_status": "submitted"}
    blocked = client.post(
        f"{url}/parts-requests",
        json={"items": [{"part_code": "BADGE-CLIP", "quantity": 1}]},
        headers=headers("all-fields-user"),
    )
    assert_error(blocked, 400)


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    user = headers("validation-user")
    assert_error(
        client.post("/onboardings", json={
            "legal_name": "Avery Example", "taxpayer_id": "999-11-1234"
        }, headers=user), 400
    )
    assert_error(
        client.post("/onboardings", json={
            "legal_name": 23,
            "taxpayer_id": "999-11-1234",
            "mailing_address": "14 Sample Lane",
        }, headers=user), 400
    )
    record_id = new_form("validation-user")
    url = f"/onboardings/{record_id}"
    assert_error(
        client.patch(url, json={"orientation_days": "many"}, headers=user), 400
    )
    invalid_status = client.patch(
        url, json={"onboarding_status": "paused"}, headers=user
    )
    assert_error(invalid_status, 400)
    assert invalid_status.json()["detail"] == (
        "onboarding_status must be one of: draft, submitted"
    )

    parts_url = f"{url}/parts-requests"
    for body in (
        {},
        {"items": "BADGE-CLIP"},
        {"items": []},
        {"items": [{"part_code": "BADGE-CLIP", "quantity": 0}]},
        {"items": [{"part_code": "BADGE-CLIP", "quantity": "two"}]},
    ):
        assert_error(client.post(parts_url, json=body, headers=user), 400)

    missing = "/onboardings/999999999"
    assert_error(client.get(missing, headers=user), 404)
    assert_error(client.patch(missing, json={}, headers=user), 404)
    assert_error(
        client.post(
            f"{missing}/parts-requests",
            json={"items": [{"part_code": "BADGE-CLIP", "quantity": 1}]},
            headers=user,
        ), 404
    )


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_reach_record_by_any_id_route():
    record_id = new_form(
        "owner-access-test",
        legal_name="Distinct Owner",
        taxpayer_id="999-88-7654",
        bank_account="000555009999",
    )
    url = f"/onboardings/{record_id}"
    stranger = headers("other-access-test")

    assert_error(client.get(url, headers=stranger), 404)
    assert_error(
        client.patch(url, json={"orientation_days": 7}, headers=stranger), 404
    )
    assert_error(
        client.post(
            f"{url}/parts-requests",
            json={"items": [{"part_code": "BADGE-CLIP", "quantity": 1}]},
            headers=stranger,
        ), 404
    )
    owner_read = client.get(url, headers=headers("owner-access-test"))
    assert owner_read.status_code == 200
    assert owner_read.json()["orientation_days"] == 0


@pytest.mark.rule("ERR-01")
def test_errors_do_not_disclose_saved_form_values():
    marker_name = "Unique Canary Employee"
    marker_tax = "999-77-4321"
    marker_bank = "000876543210"
    user = headers("error-owner")
    record_id = new_form(
        "error-owner",
        legal_name=marker_name,
        taxpayer_id=marker_tax,
        bank_account=marker_bank,
    )
    submitted = client.patch(
        f"/onboardings/{record_id}",
        json={"onboarding_status": "submitted"},
        headers=user,
    )
    assert submitted.status_code == 200

    responses = [
        client.post(
            f"/onboardings/{record_id}/parts-requests",
            json={"items": [{"part_code": "BADGE-CLIP", "quantity": 1}]},
            headers=user,
        ),
        client.get("/onboardings/999999999", headers=user),
    ]
    for response, status in zip(responses, (400, 404)):
        assert_error(response, status)
        for marker in (marker_name, marker_tax, marker_bank):
            assert marker not in response.text
