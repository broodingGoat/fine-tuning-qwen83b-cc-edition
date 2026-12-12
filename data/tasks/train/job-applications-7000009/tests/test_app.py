import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def user():
    return {"X-User-Id": f"applicant-{uuid.uuid4().hex}"}


def create(client, user, **changes):
    body = {
        "name": "Avery Example",
        "resume_text": "Experience building example projects",
        "email": "avery@example.test",
    }
    body.update(changes)
    response = client.post("/applications", headers=user, json=body)
    assert response.status_code == 200
    return response.json()["id"]


def booking_body():
    return {
        "format": "remote",
        "slots": [
            {"code": "mock-interview", "quantity": 2},
            {"code": "resume-review", "quantity": 3},
        ],
    }


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_and_full_creation(client, user):
    first = create(client, user)
    detail = client.get(f"/applications/{first}", headers=user)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": first,
        "name": "Avery Example",
        "resume_text": "Experience building example projects",
        "email": "avery@example.test",
        "skills": [],
        "open_to_roles": True,
        "stage": "draft",
    }

    second = create(
        client,
        user,
        name="Morgan Example",
        resume_text="Portfolio of sample work",
        email="morgan@example.test",
        skills=["Python", "SQL"],
        open_to_roles=False,
    )
    full = client.get(f"/applications/{second}", headers=user)
    assert full.status_code == 200
    assert full.json() == {
        "id": second,
        "name": "Morgan Example",
        "resume_text": "Portfolio of sample work",
        "email": "morgan@example.test",
        "skills": ["Python", "SQL"],
        "open_to_roles": False,
        "stage": "draft",
    }


@pytest.mark.functional
def test_patch_one_field_and_empty_patch(client, user):
    application_id = create(client, user, skills=["Python"], open_to_roles=False)
    path = f"/applications/{application_id}"
    changed = client.patch(path, headers=user, json={"name": "Updated Example"})
    assert changed.status_code == 200
    assert changed.json() == {
        "id": application_id,
        "name": "Updated Example",
        "resume_text": "Experience building example projects",
        "email": "avery@example.test",
        "skills": ["Python"],
        "open_to_roles": False,
        "stage": "draft",
    }
    unchanged = client.patch(path, headers=user, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_booking_and_data_route(client, user):
    application_id = create(client, user)
    response = client.post(
        f"/applications/{application_id}/prep-bookings",
        headers=user,
        json=booking_body(),
    )
    assert response.status_code == 200
    booking = response.json()
    assert isinstance(booking["id"], int)
    assert booking == {
        "id": booking["id"],
        "application_id": application_id,
        "format": "remote",
        "slots": booking_body()["slots"],
        "total": 5,
    }
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "avery@example.test",
        "subject": "Interview prep booked",
        "body": "Your interview prep slots are confirmed.",
    }]
    data = client.get(f"/applications/{application_id}/your-data", headers=user)
    assert data.status_code == 200
    assert set(data.json()) == {"application", "prep_bookings", "sent_to"}
    assert data.json()["application"]["id"] == application_id
    assert isinstance(data.json()["prep_bookings"], list)
    assert isinstance(data.json()["sent_to"], list)


@pytest.mark.functional
def test_invalid_inputs_and_precondition(client, user):
    missing = client.post(
        "/applications", headers=user, json={"name": "Avery", "email": "a@example.test"}
    )
    assert_error(missing, 400)
    wrong = client.post(
        "/applications",
        headers=user,
        json={"name": "Avery", "resume_text": "Sample", "email": "a@example.test",
              "skills": "Python"},
    )
    assert_error(wrong, 400)

    application_id = create(client, user)
    path = f"/applications/{application_id}"
    assert_error(client.patch(path, headers=user, json={"open_to_roles": "yes"}), 400)
    assert_error(client.patch(path, headers=user, json={"stage": "screening"}), 400)
    assert_error(
        client.post(f"{path}/prep-bookings", headers=user,
                    json={"format": "remote", "slots": [{"code": "review", "quantity": 0}]}),
        400,
    )
    assert_error(
        client.post(f"{path}/prep-bookings", headers=user,
                    json={"format": "remote", "slots": [{"code": "review"}]}),
        400,
    )
    assert_error(
        client.post(f"{path}/prep-bookings", headers=user,
                    json={"format": "remote", "slots": "review"}),
        400,
    )
    assert_error(
        client.post(f"{path}/prep-bookings", headers=user,
                    json={"format": "video", "slots": [{"code": "review", "quantity": 1}]}),
        400,
    )
    closed = client.patch(path, headers=user, json={"stage": "closed"})
    assert closed.status_code == 200
    assert closed.json()["stage"] == "closed"
    assert_error(
        client.post(f"{path}/prep-bookings", headers=user, json=booking_body()), 409
    )


@pytest.mark.functional
def test_unknown_ids(client, user):
    for response in (
        client.get("/applications/999999999", headers=user),
        client.patch("/applications/999999999", headers=user, json={}),
        client.post(
            "/applications/999999999/prep-bookings",
            headers=user, json=booking_body(),
        ),
        client.get("/applications/999999999/your-data", headers=user),
    ):
        assert_error(response, 404)


@pytest.mark.rule("ERR-01")
def test_failed_precondition_does_not_echo_application(client, user):
    application_id = create(
        client, user,
        name="Distinct Applicant Example",
        resume_text="Distinct sample resume sentence",
        email="distinct-applicant@example.test",
    )
    path = f"/applications/{application_id}"
    assert client.patch(path, headers=user, json={"stage": "closed"}).status_code == 200
    response = client.post(f"{path}/prep-bookings", headers=user, json=booking_body())
    assert_error(response, 409)
    message = response.json()["error"]
    for value in (
        "Distinct Applicant Example",
        "Distinct sample resume sentence",
        "distinct-applicant@example.test",
        "Traceback",
    ):
        assert value not in message


@pytest.mark.rule("TRN-01")
def test_data_route_reports_bookings_and_actual_destination(client, user):
    application_id = create(client, user, skills=["Python"], open_to_roles=False)
    path = f"/applications/{application_id}"
    before = client.get(f"{path}/your-data", headers=user)
    assert before.status_code == 200
    assert before.json()["prep_bookings"] == []
    assert before.json()["sent_to"] == []

    made = client.post(f"{path}/prep-bookings", headers=user, json=booking_body())
    assert made.status_code == 200
    assert len(integrations.calls("email")) == 1
    after = client.get(f"{path}/your-data", headers=user)
    assert after.status_code == 200
    assert after.json()["application"] == client.get(path, headers=user).json()
    assert after.json()["prep_bookings"] == [made.json()]
    assert after.json()["sent_to"] == ["email"]
