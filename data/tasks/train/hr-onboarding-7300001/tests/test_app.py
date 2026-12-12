import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user="employee.5550100@example.test"):
    return {"X-User-Id": user}


def create(user="employee.5550100@example.test", **fields):
    body = {"legal_name": "Taylor Example", "ssn": "000-12-3456"}
    body.update(fields)
    response = client.post("/onboardings", json=body, headers=headers(user))
    assert response.status_code == 200
    return response.json()["id"]


def submit(record_id, user="employee.5550100@example.test"):
    response = client.patch(
        f"/onboardings/{record_id}",
        json={"stage": "submitted"},
        headers=headers(user),
    )
    assert response.status_code == 200


def batch_body():
    return {
        "delivery_address": "18 Example Way, Test City",
        "fulfillment_method": "courier",
        "items": [
            {"kit_code": "WELCOME", "quantity": 2},
            {"kit_code": "DESK", "quantity": 3},
        ],
    }


@pytest.mark.functional
def test_required_fields_defaults_and_empty_patch():
    record_id = create()
    response = client.get(f"/onboardings/{record_id}", headers=headers())
    assert response.status_code == 200
    expected = {
        "id": record_id,
        "owner_user_id": "employee.5550100@example.test",
        "legal_name": "Taylor Example",
        "ssn": "000-12-3456",
        "bank_account": None,
        "kit_allowance": 0,
        "stage": "draft",
    }
    assert response.json() == expected

    response = client.patch(f"/onboardings/{record_id}", json={}, headers=headers())
    assert response.status_code == 200
    assert response.json() == expected

    response = client.get(f"/onboardings/{record_id}/your-data", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "record": expected,
        "kit_batches": [],
        "shared_with": ["analytics"],
    }


@pytest.mark.functional
def test_all_fields_and_single_field_patch():
    record_id = create(
        bank_account="0001234500",
        kit_allowance=7,
    )
    before = client.get(f"/onboardings/{record_id}", headers=headers()).json()
    assert before["bank_account"] == "0001234500"
    assert before["kit_allowance"] == 7
    response = client.patch(
        f"/onboardings/{record_id}",
        json={"legal_name": "Taylor Updated"},
        headers=headers(),
    )
    assert response.status_code == 200
    assert response.json() == {**before, "legal_name": "Taylor Updated"}


@pytest.mark.functional
def test_batch_total_and_precondition():
    record_id = create()
    url = f"/onboardings/{record_id}/kit-batches"
    response = client.post(url, json=batch_body(), headers=headers())
    assert response.status_code == 409
    assert set(response.json()) == {"error"}

    submit(record_id)
    response = client.post(url, json=batch_body(), headers=headers())
    assert response.status_code == 200
    result = response.json()
    assert result == {
        "id": result["id"],
        "onboarding_id": record_id,
        **batch_body(),
        "total_quantity": 5,
    }
    assert isinstance(result["id"], int)


@pytest.mark.functional
def test_bad_input_is_400():
    bad_creates = [
        {"legal_name": "Taylor Example"},
        {"legal_name": 17, "ssn": "000-12-3456"},
        {"legal_name": "Taylor Example", "ssn": "000-12-3456", "kit_allowance": "7"},
    ]
    for body in bad_creates:
        response = client.post("/onboardings", json=body, headers=headers())
        assert response.status_code == 400
        assert set(response.json()) == {"error"}

    record_id = create()
    for body in ({"kit_allowance": "7"}, {"stage": "closed"}):
        response = client.patch(
            f"/onboardings/{record_id}", json=body, headers=headers()
        )
        assert response.status_code == 400
        assert set(response.json()) == {"error"}
    assert response.json() == {"error": "stage must be one of: draft, submitted"}

    submit(record_id)
    for body in (
        {**batch_body(), "items": [{"kit_code": "WELCOME", "quantity": 0}]},
        {**batch_body(), "items": [{"kit_code": "WELCOME", "quantity": "2"}]},
        {**batch_body(), "fulfillment_method": "drone"},
        {"delivery_address": "18 Example Way", "fulfillment_method": "desk"},
    ):
        response = client.post(
            f"/onboardings/{record_id}/kit-batches",
            json=body,
            headers=headers(),
        )
        assert response.status_code == 400
        assert set(response.json()) == {"error"}
        if body.get("fulfillment_method") == "drone":
            assert response.json() == {
                "error": "fulfillment_method must be one of: desk, courier"
            }


@pytest.mark.functional
def test_unknown_ids():
    unknown = 999999999
    requests = [
        client.get(f"/onboardings/{unknown}", headers=headers()),
        client.patch(f"/onboardings/{unknown}", json={}, headers=headers()),
        client.post(
            f"/onboardings/{unknown}/kit-batches",
            json=batch_body(),
            headers=headers(),
        ),
        client.get(f"/onboardings/{unknown}/your-data", headers=headers()),
    ]
    for response in requests:
        assert response.status_code == 404
        assert set(response.json()) == {"error"}


@pytest.mark.rule("ERR-01")
def test_unknown_record_errors_do_not_echo_caller_or_other_records():
    caller = "casey.5550199@example.test"
    other_name = "Morgan Canary"
    other_ssn = "000-55-0198"
    create("other.5550198@example.test", legal_name=other_name, ssn=other_ssn)
    for path in ("/onboardings/999999999", "/onboardings/999999999/your-data"):
        response = client.get(path, headers=headers(caller))
        assert response.status_code == 404
        assert set(response.json()) == {"error"}
        message = response.json()["error"]
        assert isinstance(message, str) and 0 < len(message) < 100
        for value in (caller, other_name, other_ssn, "Traceback", "KeyError"):
            assert value not in response.text


@pytest.mark.rule("TRN-01")
def test_your_data_includes_saved_batches_and_actual_service():
    user = "riley.5550177@example.test"
    record_id = create(user, bank_account="0009988776", kit_allowance=4)
    submit(record_id, user)
    response = client.post(
        f"/onboardings/{record_id}/kit-batches",
        json=batch_body(),
        headers=headers(user),
    )
    assert response.status_code == 200
    saved_batch = response.json()

    response = client.get(
        f"/onboardings/{record_id}/your-data", headers=headers(user)
    )
    assert response.status_code == 200
    data = response.json()
    assert data["record"] == client.get(
        f"/onboardings/{record_id}", headers=headers(user)
    ).json()
    assert data["kit_batches"] == [saved_batch]
    assert set(data["shared_with"]) == {
        call["service"] for call in integrations.CALLS
    }
