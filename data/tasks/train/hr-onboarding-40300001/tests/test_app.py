import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def form_data(**changes):
    data = {
        "name": "Mira Example",
        "ssn": "731-42-6089",
        "bank_account": "840061237159",
        "home_address": "18 Fictional Crescent",
        "work_email": "mira@example.test",
        "emergency_contact_phone": "202-555-0147",
        "start_date": "2031-04-19",
        "onboarding_notes": "Use the east entrance on the first morning.",
        "payroll_cycle": "monthly",
    }
    data.update(changes)
    return data


def create(client, user, **changes):
    response = client.post("/forms", json=form_data(**changes), headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def check(client, user, form_id, item="desk_setup", comment="Equipment is ready"):
    return client.post(
        f"/forms/{form_id}/checks",
        json={"item": item, "comment": comment},
        headers=headers(user),
    )


@pytest.mark.functional
def test_success_paths_and_response_shapes(client):
    user = "functional-success"
    form_id = create(client, user)

    added = check(client, user, form_id)
    assert added.status_code == 201
    assert set(added.json()) == {"check_id"}
    check_id = added.json()["check_id"]

    submitted = client.post(f"/forms/{form_id}/submit", json={}, headers=headers(user))
    assert submitted.status_code == 200
    assert submitted.json() == {"id": form_id, "state": "submitted"}

    exported = client.get("/me/data", headers=headers(user))
    assert exported.status_code == 200
    assert set(exported.json()) == {"forms"}
    record = next(f for f in exported.json()["forms"] if f["id"] == form_id)
    assert set(record) == {
        "id", "user_id", "name", "ssn", "bank_account", "home_address",
        "work_email", "emergency_contact_phone", "start_date",
        "onboarding_notes", "payroll_cycle", "state", "checks", "sent_to",
    }
    assert record["user_id"] == user
    assert record["state"] == "submitted"
    assert record["checks"] == [
        {"check_id": check_id, "item": "desk_setup", "comment": "Equipment is ready"}
    ]
    assert isinstance(record["sent_to"], list)
    assert len(integrations.calls("email")) == 1


@pytest.mark.functional
def test_unknown_ids(client):
    user = "functional-unknown"
    assert check(client, user, 987654321).status_code == 404
    assert client.post(
        "/forms/987654321/submit", json={}, headers=headers(user)
    ).status_code == 404


@pytest.mark.functional
def test_missing_wrong_type_and_restricted_value(client):
    user = "functional-inputs"
    missing = form_data()
    del missing["bank_account"]
    assert client.post("/forms", json=missing, headers=headers(user)).status_code == 400
    assert client.post(
        "/forms", json=form_data(start_date=20310419), headers=headers(user)
    ).status_code == 400
    invalid = client.post(
        "/forms", json=form_data(payroll_cycle="fortnightly"), headers=headers(user)
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid payroll_cycle"}

    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": "desk_setup"},
        headers=headers(user),
    ).status_code == 400
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": 12, "comment": "Ready"},
        headers=headers(user),
    ).status_code == 400
    assert client.post("/forms", json=form_data()).status_code == 400


@pytest.mark.functional
def test_business_preconditions(client):
    user = "functional-preconditions"
    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400

    assert check(client, user, form_id).status_code == 201
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400
    assert check(client, user, form_id).status_code == 400


@pytest.mark.functional
def test_required_event_lines(client, caplog):
    user = "functional-events"
    with caplog.at_level(logging.DEBUG):
        form_id = create(client, user)
        added = check(client, user, form_id)
        assert added.status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={}, headers=headers(user)
        ).status_code == 200

    messages = [
        record.getMessage() for record in caplog.records
        if record.name == "app" and record.levelno == logging.INFO
    ]
    assert any("form created" in m and str(form_id) in m for m in messages)
    assert any(
        "check added" in m
        and str(form_id) in m
        and str(added.json()["check_id"]) in m
        for m in messages
    )
    assert any(
        "form submitted" in m and str(form_id) in m and "submitted" in m
        for m in messages
    )


@pytest.mark.rule("LOG-01")
def test_values_absent_from_all_logging_including_errors(client, caplog, capsys):
    for logger in [logging.getLogger(), logging.getLogger("app")] + [
        obj for obj in logging.Logger.manager.loggerDict.values()
        if isinstance(obj, logging.Logger)
    ]:
        logger.setLevel(logging.DEBUG)

    data = form_data(
        name="Vesper Canaryword",
        ssn="695-83-1742",
        bank_account="990084753162",
        home_address="72 Canaryword Quay",
        work_email="vesper@example.test",
        emergency_contact_phone="303-555-0198",
        start_date="2032-07-26",
        onboarding_notes="Canaryword blue staircase instructions",
    )
    with caplog.at_level(logging.DEBUG):
        created = client.post(
            "/forms", json=data, headers=headers("log-canary-user")
        )
        assert created.status_code == 201
        form_id = created.json()["id"]
        assert check(
            client, "log-canary-user", form_id,
            "Canaryword badge", "Canaryword check comment",
        ).status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={},
            headers=headers("log-canary-user"),
        ).status_code == 200
        assert client.post(
            "/forms",
            json=form_data(payroll_cycle="Canaryword invalid cycle"),
            headers=headers("log-canary-user"),
        ).status_code == 422
        assert client.post(
            "/forms", json=form_data(ssn=123456789),
            headers=headers("log-canary-user"),
        ).status_code == 400
        assert client.post(
            f"/forms/{form_id}/checks",
            json={"item": "Canaryword late", "comment": "Canaryword rejected note"},
            headers=headers("log-canary-user"),
        ).status_code == 400

    captured = capsys.readouterr()
    output = (
        "\n".join(r.getMessage() for r in caplog.records)
        + captured.out + captured.err
    )
    for value in (
        "Vesper", "Canaryword", "695-83-1742", "990084753162",
        "vesper@example.test", "2032-07-26",
    ):
        assert value not in output
    digits = "".join(c for c in output if c.isdigit())
    assert "3035550198" not in digits


@pytest.mark.rule("TRN-01")
def test_your_data_contains_every_stored_entry_and_actual_destination(client):
    user = "transparency-employee"
    details = form_data(
        name="Juniper Sample",
        ssn="621-54-8037",
        bank_account="440095728361",
        home_address="51 Demonstration Road",
        work_email="juniper@example.test",
        emergency_contact_phone="415-555-0136",
        start_date="2033-06-11",
        onboarding_notes="Orientation at the north lobby.",
        payroll_cycle="weekly",
    )
    response = client.post("/forms", json=details, headers=headers(user))
    assert response.status_code == 201
    form_id = response.json()["id"]
    added = check(
        client, user, form_id, "identity_documents",
        "Original documents checked at reception",
    )
    assert added.status_code == 201
    check_id = added.json()["check_id"]

    before = client.get("/me/data", headers=headers(user))
    assert before.status_code == 200
    record_before = next(f for f in before.json()["forms"] if f["id"] == form_id)
    assert record_before["sent_to"] == []
    assert record_before["state"] == "draft"

    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "juniper@example.test",
        "subject": "Onboarding form submitted",
        "body": "Your onboarding form has been submitted.",
    }]

    response = client.get("/me/data", headers=headers(user))
    assert response.status_code == 200
    record = next(f for f in response.json()["forms"] if f["id"] == form_id)
    assert record == {
        "id": form_id,
        "user_id": user,
        **details,
        "state": "submitted",
        "checks": [{
            "check_id": check_id,
            "item": "identity_documents",
            "comment": "Original documents checked at reception",
        }],
        "sent_to": ["email"],
    }
    other = client.get("/me/data", headers=headers("transparency-other"))
    assert other.status_code == 200
    assert all(f["id"] != form_id for f in other.json()["forms"])
