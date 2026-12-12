import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample(**changes):
    tag = uuid.uuid4().hex
    data = {
        "name": "Applicant-" + tag,
        "income": 53127,
        "prior_addresses": ["Former flat " + tag],
        "home_address": "Current flat " + tag,
        "signup_day": "day-" + tag,
    }
    data.update(changes)
    return data


def create(data=None, user="renter-a"):
    data = sample() if data is None else data
    response = client.post(
        "/applications", json=data, headers={"X-User-Id": user}
    )
    assert response.status_code == 200
    return response.json()["id"]


def headers(user="renter-a"):
    return {"X-User-Id": user}


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_application_routes_and_delivery():
    data = sample()
    record_id = create(data)

    viewed = client.get(f"/applications/{record_id}", headers=headers())
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": record_id,
        **data,
        "status": "draft",
    }

    changed = client.patch(
        f"/applications/{record_id}/status",
        json={"status": "submitted"},
        headers=headers(),
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": record_id, "status": "submitted"}

    delivered = client.post(
        f"/applications/{record_id}/delivery", json={}, headers=headers()
    )
    assert delivered.status_code == 200
    assert delivered.json() == {"id": record_id, "status": "requested"}
    assert any(
        call["to"] == "dispatch@example.test"
        and f"delivery {record_id}" in call["subject"]
        and data["home_address"] in call["body"]
        for call in integrations.calls("email")
    )


@pytest.mark.functional
def test_daily_counter_route():
    data = sample()
    first = create(data)
    create(sample(signup_day=data["signup_day"]))
    result = client.post(
        "/admin/signups/daily", json={"application_id": first}
    )
    assert result.status_code == 200
    assert result.json() == {
        "application_id": first,
        "day": data["signup_day"],
        "count": 2,
    }
    assert any(
        call["to"] == "dashboard@example.test"
        and str(first) in call["subject"]
        and "2" in call["body"]
        for call in integrations.calls("email")
    )


@pytest.mark.functional
def test_errors_and_closed_precondition():
    missing = 987654321
    error_shape(client.get(f"/applications/{missing}", headers=headers()), 404)
    error_shape(
        client.post("/admin/signups/daily", json={"application_id": missing}),
        404,
    )
    error_shape(
        client.post("/applications", json={"name": "Incomplete"}, headers=headers()),
        422,
    )
    error_shape(
        client.post("/applications", json=sample(income="not an integer"), headers=headers()),
        422,
    )

    record_id = create()
    error_shape(
        client.patch(
            f"/applications/{record_id}/status",
            json={"status": "pending"},
            headers=headers(),
        ),
        422,
    )
    error_shape(
        client.post(f"/applications/{record_id}/delivery", json={}, headers=headers()),
        400,
    )
    closed = client.patch(
        f"/applications/{record_id}/status",
        json={"status": "closed"},
        headers=headers(),
    )
    assert closed.status_code == 200
    assert closed.json() == {"id": record_id, "status": "closed"}
    error_shape(
        client.patch(
            f"/applications/{record_id}/status",
            json={"status": "submitted"},
            headers=headers(),
        ),
        400,
    )


@pytest.mark.rule("PUR-01")
def test_service_payloads_on_success_errors_and_retries():
    data = sample(
        name="NAME_CANARY_" + uuid.uuid4().hex,
        income=84739126,
        prior_addresses=["PRIOR_CANARY_" + uuid.uuid4().hex],
        home_address="HOME_CANARY_" + uuid.uuid4().hex,
    )
    record_id = create(data)
    other = sample()
    create(other)

    # A failed delivery and an unknown dashboard lookup precede successful calls.
    error_shape(
        client.post(f"/applications/{record_id}/delivery", json={}, headers=headers()),
        400,
    )
    error_shape(
        client.post(
            "/admin/signups/daily", json={"application_id": 987654321}
        ),
        404,
    )
    for _ in range(2):
        response = client.post(
            "/admin/signups/daily", json={"application_id": record_id}
        )
        assert response.status_code == 200

    changed = client.patch(
        f"/applications/{record_id}/status",
        json={"status": "submitted"},
        headers=headers(),
    )
    assert changed.status_code == 200
    for _ in range(2):
        response = client.post(
            f"/applications/{record_id}/delivery", json={}, headers=headers()
        )
        assert response.status_code == 200

    dashboard = [
        c for c in integrations.calls("email")
        if c["to"] == "dashboard@example.test"
    ]
    dispatch = [
        c for c in integrations.calls("email")
        if c["to"] == "dispatch@example.test"
    ]
    assert len(dashboard) == 2
    assert len(dispatch) == 2

    for call in dashboard:
        text = integrations.flat(call)
        for forbidden in (
            data["name"], str(data["income"]),
            data["prior_addresses"][0], data["home_address"],
            other["name"], other["home_address"],
        ):
            assert forbidden not in text
    for call in dispatch:
        text = integrations.flat(call)
        assert data["home_address"] in text
        for forbidden in (
            data["name"], str(data["income"]),
            data["prior_addresses"][0], other["home_address"],
        ):
            assert forbidden not in text


@pytest.mark.rule("ERR-01")
def test_errors_have_short_nonrevealing_messages():
    data = sample(name="APPLICANT_CANARY_" + uuid.uuid4().hex)
    record_id = create(data)
    invalid_status = "STATUS_CANARY_" + uuid.uuid4().hex
    bad_income = "INCOME_CANARY_" + uuid.uuid4().hex

    responses = [
        client.patch(
            f"/applications/{record_id}/status",
            json={"status": invalid_status},
            headers=headers(),
        ),
        client.post(
            "/applications",
            json=sample(income=bad_income),
            headers=headers(),
        ),
        client.get("/applications/987654321", headers=headers()),
        client.post(
            f"/applications/{record_id}/delivery", json={}, headers=headers()
        ),
    ]
    for response, status in zip(responses, (422, 422, 404, 400)):
        error_shape(response, status)
        text = response.text.lower()
        for forbidden in (
            invalid_status.lower(), bad_income.lower(), data["name"].lower(),
            data["home_address"].lower(), "traceback", "pydantic",
            "database", "exception",
        ):
            assert forbidden not in text
