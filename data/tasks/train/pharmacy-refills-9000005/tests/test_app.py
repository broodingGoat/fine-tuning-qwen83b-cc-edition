import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
users = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample():
    n = next(users)
    return {
        "name": f"Casey Example{n}",
        "dob": "1984-03-17",
        "drug": f"Testpril-{n}771",
        "prescriber": f"Dr Sample{n}",
        "home_address": f"{n}41 Example Lane, Testville 555-0109",
        "visit_date": "2034-08-19",
    }


def create(data=None, user=None):
    user = user or f"caller-{next(users)}"
    data = data or sample()
    response = client.post("/refills", json=data, headers={"X-User-Id": user})
    assert response.status_code == 201
    return response.json()["id"], user, data


def headers(user):
    return {"X-User-Id": user}


def error_shape(response):
    body = response.json()
    assert set(body) == {"error"}
    assert isinstance(body["error"], str)
    assert body["error"]


@pytest.mark.functional
def test_route_successes_and_partner_jobs():
    record_id, user, data = create()
    h = headers(user)

    viewed = client.get(f"/refills/{record_id}", headers=h)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": record_id, **data, "status": "pending"}

    delivery = client.post(f"/refills/{record_id}/delivery", headers=h)
    assert delivery.status_code == 200
    assert delivery.json() == {"id": record_id, "delivery": "requested"}
    assert any(
        call["partner"] == "courier"
        and call["data"]["id"] == record_id
        and call["data"]["home_address"] == data["home_address"]
        for call in integrations.calls("partner")
    )

    updated = client.patch(
        f"/refills/{record_id}/status",
        json={"status": "completed"},
        headers=h,
    )
    assert updated.status_code == 200
    assert updated.json() == {"id": record_id, "status": "completed"}

    survey = client.post(f"/refills/{record_id}/survey", headers=h)
    assert survey.status_code == 200
    assert survey.json() == {"id": record_id, "survey": "sent"}
    assert any(
        call["partner"] == "feedback-survey"
        and call["data"]["id"] == record_id
        and call["data"]["visit_date"] == data["visit_date"]
        and call["data"]["status"] == "completed"
        for call in integrations.calls("partner")
    )


@pytest.mark.functional
def test_unknown_id_and_input_errors():
    record_id, user, data = create()
    h = headers(user)
    missing = record_id + 1000000

    for method, path in (
        ("get", f"/refills/{missing}"),
        ("patch", f"/refills/{missing}/status"),
        ("post", f"/refills/{missing}/delivery"),
        ("post", f"/refills/{missing}/survey"),
    ):
        kwargs = {"json": {"status": "ready"}} if method == "patch" else {}
        response = getattr(client, method)(path, headers=h, **kwargs)
        assert response.status_code == 404
        error_shape(response)

    for response in (
        client.post("/refills", json={**data, "dob": 123}, headers=h),
        client.post("/refills", json={"name": "Casey"}, headers=h),
        client.patch(f"/refills/{record_id}/status", json={}, headers=h),
        client.patch(
            f"/refills/{record_id}/status", json={"status": 9}, headers=h
        ),
    ):
        assert response.status_code == 400
        error_shape(response)

    invalid = client.patch(
        f"/refills/{record_id}/status",
        json={"status": "dispatched"},
        headers=h,
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid status"}

    early = client.post(f"/refills/{record_id}/survey", headers=h)
    assert early.status_code == 400
    error_shape(early)

    assert client.patch(
        f"/refills/{record_id}/status",
        json={"status": "completed"},
        headers=h,
    ).status_code == 200
    closed = client.patch(
        f"/refills/{record_id}/status",
        json={"status": "ready"},
        headers=h,
    )
    assert closed.status_code == 400
    error_shape(closed)


@pytest.mark.functional
def test_partner_failure_and_retry(monkeypatch):
    record_id, user, _ = create()
    h = headers(user)
    original = integrations.share_with_partner

    def unavailable(partner, data):
        raise RuntimeError("partner unavailable")

    monkeypatch.setattr(integrations, "share_with_partner", unavailable)
    failed = client.post(f"/refills/{record_id}/delivery", headers=h)
    assert failed.status_code == 502
    error_shape(failed)

    monkeypatch.setattr(integrations, "share_with_partner", original)
    retried = client.post(f"/refills/{record_id}/delivery", headers=h)
    assert retried.status_code == 200
    assert retried.json() == {"id": record_id, "delivery": "requested"}


@pytest.mark.rule("PUR-01")
def test_partner_payloads_follow_each_job_including_retry(monkeypatch):
    record_id, user, data = create()
    h = headers(user)
    assert client.patch(
        f"/refills/{record_id}/status",
        json={"status": "completed"},
        headers=h,
    ).status_code == 200

    original = integrations.share_with_partner
    attempts = 0

    def fail_after_dispatch(partner, payload):
        nonlocal attempts
        attempts += 1
        original(partner, payload)
        if attempts == 1:
            raise RuntimeError("temporary outage")
        return True

    monkeypatch.setattr(integrations, "share_with_partner", fail_after_dispatch)
    assert client.post(f"/refills/{record_id}/survey", headers=h).status_code == 502
    assert client.post(f"/refills/{record_id}/survey", headers=h).status_code == 200
    assert client.post(f"/refills/{record_id}/delivery", headers=h).status_code == 200

    assert client.post(f"/refills/{record_id + 1000000}/survey", headers=h).status_code == 404

    calls = integrations.calls("partner")
    assert len(calls) == 3
    for call in calls:
        text = integrations.flat(call)
        if call["partner"] == "feedback-survey":
            assert call["data"] == {
                "id": record_id,
                "visit_date": data["visit_date"],
                "status": "completed",
            }
            forbidden = ("name", "dob", "drug", "prescriber", "home_address")
        else:
            assert call["partner"] == "courier"
            assert call["data"] == {
                "id": record_id,
                "home_address": data["home_address"],
            }
            forbidden = ("name", "dob", "drug", "prescriber", "visit_date")
        for field in forbidden:
            assert data[field] not in text


@pytest.mark.rule("ERR-01")
def test_errors_never_echo_record_values_or_partner_details(monkeypatch):
    record_id, user, data = create()
    h = headers(user)

    responses = [
        client.post(f"/refills/{record_id}/survey", headers=h),
        client.patch(
            f"/refills/{record_id}/status",
            json={"status": "invalid-choice-8391"},
            headers=h,
        ),
        client.post("/refills", json={**data, "dob": 1874}, headers=h),
        client.get(f"/refills/{record_id + 1000000}", headers=h),
    ]
    assert client.patch(
        f"/refills/{record_id}/status",
        json={"status": "completed"},
        headers=h,
    ).status_code == 200
    responses.append(
        client.patch(
            f"/refills/{record_id}/status",
            json={"status": "ready"},
            headers=h,
        )
    )

    def broken(partner, payload):
        raise RuntimeError(f"database failure for {data['home_address']}")

    monkeypatch.setattr(integrations, "share_with_partner", broken)
    responses.append(client.post(f"/refills/{record_id}/delivery", headers=h))
    responses.append(client.post(f"/refills/{record_id}/survey", headers=h))

    for response in responses:
        error_shape(response)
        message = response.json()["error"]
        assert len(message) <= 80
        assert "invalid-choice-8391" not in message
        assert "database" not in message.lower()
        assert "traceback" not in message.lower()
        for value in data.values():
            assert value not in message
