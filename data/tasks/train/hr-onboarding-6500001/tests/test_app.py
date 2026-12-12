import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "employee-17"}
BASE = {
    "legal_name": "Avery Example",
    "tax_ssn": "900-12-3456",
    "payroll_account": "FAKE-ACCOUNT-7788",
}
TASKS = [
    {"code": "identity_check", "quantity": 2},
    {"code": "payroll_entry", "quantity": 1},
]


def create(**changes):
    response = client.post("/onboarding", headers=HEADERS, json={**BASE, **changes})
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"]


@pytest.mark.functional
def test_create_defaults_and_detail():
    record_id = create()
    response = client.get(f"/onboarding/{record_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "employee_user_id": "employee-17",
        **BASE,
        "mailing_addresses": [],
        "direct_deposit_enabled": True,
    }


@pytest.mark.functional
def test_create_all_fields_and_patch_only_sent_fields():
    record_id = create(
        mailing_addresses=["42 Sample Street, Testville"],
        direct_deposit_enabled=False,
    )
    url = f"/onboarding/{record_id}"
    original = client.get(url, headers=HEADERS)
    assert original.status_code == 200
    assert original.json()["mailing_addresses"] == ["42 Sample Street, Testville"]
    assert original.json()["direct_deposit_enabled"] is False

    changed = client.patch(url, headers=HEADERS, json={"legal_name": "Avery Updated"})
    assert changed.status_code == 200
    assert changed.json() == {**original.json(), "legal_name": "Avery Updated"}

    unchanged = client.patch(url, headers=HEADERS, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_booking_total_and_business_precondition():
    record_id = create()
    url = f"/onboarding/{record_id}/setup-bookings"
    body = {"processing_lane": "standard", "setup_tasks": TASKS}
    booking = client.post(url, headers=HEADERS, json=body)
    assert booking.status_code == 201
    assert booking.json() == {
        "id": booking.json()["id"],
        "onboarding_id": record_id,
        "total": 55,
    }
    assert_error(client.post(url, headers=HEADERS, json=body), 400)


@pytest.mark.functional
def test_bad_input_and_unknown_ids():
    assert_error(client.post("/onboarding", headers=HEADERS, json={"legal_name": "A"}), 422)
    assert_error(client.post("/onboarding", headers=HEADERS, json={**BASE, "legal_name": ""}), 422)
    assert_error(
        client.post("/onboarding", headers=HEADERS, json={**BASE, "direct_deposit_enabled": "yes"}),
        422,
    )
    record_id = create()
    assert_error(
        client.patch(f"/onboarding/{record_id}", headers=HEADERS, json={"mailing_addresses": 12}),
        422,
    )
    url = f"/onboarding/{record_id}/setup-bookings"
    assert_error(client.post(url, headers=HEADERS, json={"processing_lane": "standard"}), 422)
    assert_error(
        client.post(
            url,
            headers=HEADERS,
            json={
                "processing_lane": "standard",
                "setup_tasks": [{"code": "identity_check", "quantity": "two"}],
            },
        ),
        422,
    )
    assert_error(
        client.post(
            url,
            headers=HEADERS,
            json={
                "processing_lane": "standard",
                "setup_tasks": [{"code": "unknown_code", "quantity": 1}],
            },
        ),
        422,
    )
    bad_lane = client.post(
        url,
        headers=HEADERS,
        json={"processing_lane": "express", "setup_tasks": TASKS},
    )
    assert_error(bad_lane, 400)
    assert bad_lane.json()["detail"] == "processing_lane must be one of: standard, priority"

    for response in (
        client.get("/onboarding/999999999", headers=HEADERS),
        client.patch("/onboarding/999999999", headers=HEADERS, json={}),
        client.post(
            "/onboarding/999999999/setup-bookings",
            headers=HEADERS,
            json={"processing_lane": "standard", "setup_tasks": TASKS},
        ),
    ):
        assert_error(response, 404)


@pytest.mark.functional
def test_admin_list_success():
    record_id = create()
    response = client.get("/admin/onboarding-list")
    assert response.status_code == 200
    assert isinstance(response.json()["records"], list)
    assert any(
        row["id"] == record_id and row["legal_name"] == BASE["legal_name"]
        for row in response.json()["records"]
    )


@pytest.mark.rule("ERR-01")
def test_booking_error_does_not_return_record_values():
    record_id = create(
        legal_name="Canary Employee",
        tax_ssn="900-88-7654",
        payroll_account="FAKE-ACCOUNT-CANARY-991",
        mailing_addresses=["88 Canary Road, Testville"],
    )
    url = f"/onboarding/{record_id}/setup-bookings"
    body = {"processing_lane": "standard", "setup_tasks": TASKS}
    assert client.post(url, headers=HEADERS, json=body).status_code == 201
    response = client.post(url, headers=HEADERS, json=body)
    assert_error(response, 400)
    for value in ("Canary Employee", "900-88-7654", "FAKE-ACCOUNT-CANARY-991", "88 Canary Road"):
        assert value not in response.json()["detail"]


@pytest.mark.rule("MIN-01")
def test_admin_list_contains_only_display_fields():
    record_id = create(
        legal_name="List Canary",
        tax_ssn="900-77-6543",
        payroll_account="FAKE-LIST-ACCOUNT-661",
        mailing_addresses=["66 List Lane, Testville"],
        direct_deposit_enabled=False,
    )
    response = client.get("/admin/onboarding-list")
    assert response.status_code == 200
    matches = [row for row in response.json()["records"] if row["id"] == record_id]
    assert matches == [{"id": record_id, "legal_name": "List Canary"}]
