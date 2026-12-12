import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def subscriber(**changes):
    token = uuid.uuid4().hex
    data = {
        "email": f"{token}@example.test",
        "name": f"Name{token}",
        "date_of_birth": "1999-06-07",
        "interests": [f"Interest{token}"],
        "category": "tech",
    }
    data.update(changes)
    return data


def create(data, user="reader-one"):
    return client.post("/subscriptions", json=data, headers={"X-User-Id": user})


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)


@pytest.mark.functional
def test_create_read_and_weekly_report():
    before = client.post("/admin/reports/weekly", json={"category": "tech"})
    assert before.status_code == 200
    assert set(before.json()) == {"category", "count"}
    baseline = before.json()["count"]
    integrations.CALLS.clear()

    data = subscriber()
    made = create(data)
    assert made.status_code == 200
    assert set(made.json()) == {"id"}
    record_id = made.json()["id"]

    confirmation = integrations.calls("email")
    assert confirmation == [{
        "service": "email",
        "to": data["email"],
        "subject": "Subscription confirmed",
        "body": "Welcome to the newsletter",
    }]

    read = client.get(f"/subscriptions/{record_id}", headers={"X-User-Id": "reader-one"})
    assert read.status_code == 200
    assert read.json() == {"id": record_id, **data}

    report = client.post("/admin/reports/weekly", json={"category": "tech"})
    assert report.status_code == 200
    assert report.json() == {"category": "tech", "count": baseline + 1}
    assert integrations.calls("analytics")[-1]["event"] == "weekly_subscriptions"
    assert integrations.calls("analytics")[-1]["properties"]["category"] == "tech"
    assert integrations.calls("analytics")[-1]["properties"]["count"] == baseline + 1


@pytest.mark.functional
def test_errors_and_preconditions():
    error_shape(client.get("/subscriptions/999999999", headers={"X-User-Id": "reader-one"}), 404)
    error_shape(create(subscriber(name=None)), 422)
    error_shape(create(subscriber(interests="music")), 422)
    error_shape(create(subscriber(category="sports")), 422)
    error_shape(create(subscriber(date_of_birth="not-a-date")), 422)
    error_shape(client.post("/admin/reports/weekly", json={"category": "sports"}), 422)
    error_shape(client.post("/admin/reports/weekly", json={"category": 4}), 422)
    error_shape(client.post("/admin/reports/weekly", json={}), 422)
    error_shape(client.post("/subscriptions", json=subscriber()), 422)
    error_shape(create(subscriber(date_of_birth="2015-01-01")), 409)

    data = subscriber()
    assert create(data).status_code == 200
    error_shape(create(data), 409)


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_stated_values_on_success_and_retries():
    data = subscriber()
    assert create(data, "purpose-user").status_code == 200

    rejected = subscriber(date_of_birth="2015-01-01")
    rejected["email"] = f"minor-{uuid.uuid4().hex}@example.test"
    assert create(rejected, "purpose-user").status_code == 409
    assert create(data, "purpose-user").status_code == 409
    assert client.post("/admin/reports/weekly", json={"category": "bad"}).status_code == 422

    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0] == {
        "service": "email", "to": data["email"],
        "subject": "Subscription confirmed", "body": "Welcome to the newsletter",
    }
    assert integrations.calls("analytics") == []

    for _ in range(2):
        response = client.post("/admin/reports/weekly", json={"category": "tech"})
        assert response.status_code == 200

    for call in integrations.calls("analytics"):
        assert call["event"] == "weekly_subscriptions"
        assert call["properties"] == {
            "category": "tech", "count": response.json()["count"],
        }
        text = integrations.flat(call)
        for value in (
            data["email"], data["name"], data["date_of_birth"], data["interests"][0],
            rejected["email"], rejected["name"], rejected["date_of_birth"],
            rejected["interests"][0],
        ):
            assert value not in text


@pytest.mark.rule("ERR-01")
def test_errors_have_short_nonrevealing_bodies():
    data = subscriber()
    made = create(data, "error-user")
    assert made.status_code == 200

    cases = [
        create(data, "error-user"),
        create(subscriber(name=None), "error-user"),
        create(subscriber(date_of_birth="2015-01-01"), "error-user"),
        client.get("/subscriptions/999999998", headers={"X-User-Id": "error-user"}),
        client.get(f"/subscriptions/{made.json()['id']}"),
    ]
    for response in cases:
        assert response.status_code in (404, 409, 422)
        body = response.json()
        assert set(body) == {"detail"}
        assert isinstance(body["detail"], str)
        assert len(body["detail"]) < 100
        for value in (data["email"], data["name"], data["date_of_birth"], data["interests"][0]):
            assert value not in str(body)
        for internal in ("Traceback", "Exception", "app.py", "database"):
            assert internal not in str(body)
