import logging
from datetime import date

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app, raise_server_exceptions=False)
HEADERS = {"X-User-Id": "rider-test-user"}
DETAILS = {
    "rider_name": "Rider Canary",
    "pickup": "Canary Pickup Quay",
    "dropoff": "Canary Dropoff Square",
    "email": "rider-canary@example.test",
    "birth_date": "2000-03-14",
    "trip_status": "in_progress",
}
PERSONAL_VALUES = (
    DETAILS["rider_name"],
    DETAILS["pickup"],
    DETAILS["dropoff"],
    DETAILS["email"],
    DETAILS["birth_date"],
)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    response = client.post("/receipts", headers=HEADERS, json={**DETAILS, **changes})
    assert response.status_code == 200, response.text
    receipt_id = response.json()["id"]
    assert type(receipt_id) is int
    assert response.json() == {"id": receipt_id}
    return receipt_id


def error(response, status):
    assert response.status_code == status, response.text
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_every_route_and_service_values():
    receipt_id = create()
    age = client.post(f"/receipts/{receipt_id}/age-check", headers=HEADERS, json={})
    assert age.status_code == 200
    assert age.json() == {"id": receipt_id, "eligible": True}
    age_calls = [
        call for call in integrations.calls("partner")
        if call["partner"] == "age-verifier"
    ]
    assert len(age_calls) == 1
    assert age_calls[0]["data"]["receipt_id"] == receipt_id
    assert age_calls[0]["data"]["birth_date"] == DETAILS["birth_date"]

    finish = client.post(f"/receipts/{receipt_id}/finish", headers=HEADERS, json={})
    assert finish.status_code == 200
    assert finish.json() == {"id": receipt_id, "trip_status": "completed"}

    survey = client.post(
        f"/receipts/{receipt_id}/survey", headers=HEADERS, json={"count": 2}
    )
    assert survey.status_code == 200
    assert survey.json() == {"id": receipt_id, "count": 2, "status": "sent"}
    survey_calls = [
        call for call in integrations.calls("partner")
        if call["partner"] == "feedback-survey"
    ]
    assert len(survey_calls) == 1
    assert survey_calls[0]["data"]["receipt_id"] == receipt_id
    assert survey_calls[0]["data"]["count"] == 2


@pytest.mark.functional
def test_age_check_for_younger_rider():
    today = date.today()
    receipt_id = create(birth_date=today.replace(year=today.year - 10).isoformat())
    response = client.post(f"/receipts/{receipt_id}/age-check", headers=HEADERS, json={})
    assert response.status_code == 200
    assert response.json() == {"id": receipt_id, "eligible": False}


@pytest.mark.functional
def test_unknown_ids():
    for path, body in (
        ("age-check", {}),
        ("finish", {}),
        ("survey", {"count": 1}),
    ):
        error(client.post(f"/receipts/999999999/{path}", headers=HEADERS, json=body), 404)


@pytest.mark.functional
def test_missing_wrong_types_and_restricted_value():
    for body in (
        {k: v for k, v in DETAILS.items() if k != "email"},
        {**DETAILS, "email": 17},
        {**DETAILS, "birth_date": "not-a-date"},
    ):
        error(client.post("/receipts", headers=HEADERS, json=body), 422)

    response = client.post(
        "/receipts", headers=HEADERS, json={**DETAILS, "trip_status": "cancelled"}
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid trip_status"}

    receipt_id = create(trip_status="completed")
    for body in ({}, {"count": "2"}, {"count": True}, {"count": 0}):
        error(
            client.post(f"/receipts/{receipt_id}/survey", headers=HEADERS, json=body),
            422,
        )


@pytest.mark.functional
def test_business_preconditions():
    receipt_id = create()
    path = f"/receipts/{receipt_id}"
    error(client.post(f"{path}/survey", headers=HEADERS, json={"count": 1}), 409)
    assert client.post(f"{path}/finish", headers=HEADERS, json={}).status_code == 200
    error(client.post(f"{path}/finish", headers=HEADERS, json={}), 409)
    assert client.post(
        f"{path}/survey", headers=HEADERS, json={"count": 1}
    ).status_code == 200
    error(client.post(f"{path}/survey", headers=HEADERS, json={"count": 1}), 409)


@pytest.mark.rule("PUR-01")
def test_partner_payloads_on_success_errors_and_retries():
    receipt_id = create()
    path = f"/receipts/{receipt_id}"
    error(client.post(f"{path}/survey", headers=HEADERS, json={"count": 3}), 409)
    assert client.post(f"{path}/age-check", headers=HEADERS, json={}).status_code == 200
    assert client.post(f"{path}/age-check", headers=HEADERS, json={}).status_code == 200
    assert client.post(f"{path}/finish", headers=HEADERS, json={}).status_code == 200
    error(client.post(f"{path}/survey", headers=HEADERS, json={"count": "bad"}), 422)
    assert client.post(
        f"{path}/survey", headers=HEADERS, json={"count": 3}
    ).status_code == 200
    error(client.post(f"{path}/survey", headers=HEADERS, json={"count": 3}), 409)

    for call in integrations.CALLS:
        if call["service"] == "partner" and call["partner"] == "age-verifier":
            assert call["data"] == {
                "receipt_id": receipt_id,
                "birth_date": DETAILS["birth_date"],
            }
            forbidden = PERSONAL_VALUES[:-1]
        elif call["service"] == "partner" and call["partner"] == "feedback-survey":
            assert call["data"] == {"receipt_id": receipt_id, "count": 3}
            forbidden = PERSONAL_VALUES
        else:
            forbidden = PERSONAL_VALUES
        for value in forbidden:
            assert value not in integrations.flat(call)


@pytest.mark.rule("LOG-01")
def test_logs_and_console_exclude_receipt_details(caplog, capsys, monkeypatch):
    caplog.set_level(logging.DEBUG)
    for obj in list(logging.root.manager.loggerDict.values()):
        if isinstance(obj, logging.Logger):
            monkeypatch.setattr(obj, "level", logging.DEBUG)

    error(
        client.post(
            "/receipts", headers=HEADERS, json={**DETAILS, "trip_status": "cancelled"}
        ),
        422,
    )
    receipt_id = create()
    path = f"/receipts/{receipt_id}"
    error(client.post(f"{path}/survey", headers=HEADERS, json={"count": 1}), 409)
    assert client.post(f"{path}/age-check", headers=HEADERS, json={}).status_code == 200
    assert client.post(f"{path}/finish", headers=HEADERS, json={}).status_code == 200
    assert client.post(
        f"{path}/survey", headers=HEADERS, json={"count": 1}
    ).status_code == 200
    error(client.post(f"{path}/survey", headers=HEADERS, json={"count": 1}), 409)

    out = capsys.readouterr()
    captured = "\n".join(r.getMessage() for r in caplog.records) + out.out + out.err
    assert "receipt" in captured.lower()
    for value in PERSONAL_VALUES:
        assert value not in captured
