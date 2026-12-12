import logging

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def fresh_store():
    app.state.appointments.clear()
    app.state.next_id = 1


@pytest.fixture
def client():
    return TestClient(app)


DATA = {
    "donor_name": "Mara Example",
    "blood_type": "O+",
    "dob": "1987-04-19",
    "donor_card_number": "CARD-CANARY-731942",
    "reminder_phone": "202-555-0147",
    "visit_note": "Ask for the quiet room CANARY-NOTE-86",
}
HEADERS = {"X-User-Id": "staff-1"}


def create(client, data=None):
    return client.post("/appointments", headers=HEADERS, json=DATA if data is None else data)


@pytest.mark.functional
def test_create_read_and_check_in_with_required_events(client, caplog):
    with caplog.at_level(logging.DEBUG):
        created = create(client)
        assert created.status_code == 200
        assert created.json() == {"id": 1}

        read = client.get("/admin/appointments/1")
        assert read.status_code == 200
        assert read.json() == {"id": 1, **DATA, "arrival_status": "booked"}

        checked = client.post(
            "/appointments/1/check-in",
            headers=HEADERS,
            json={"arrival_status": "arrived"},
        )
        assert checked.status_code == 200
        assert checked.json() == {"id": 1, "arrival_status": "arrived"}

        read_again = client.get("/admin/appointments/1")
        assert read_again.status_code == 200
        assert read_again.json()["arrival_status"] == "arrived"

    lines = [r.getMessage() for r in caplog.records if r.name == "app" and r.levelno == logging.INFO]
    assert any("appointment created" in line and "1" in line for line in lines)
    assert any("check-in recorded" in line and "1" in line for line in lines)


@pytest.mark.functional
def test_unknown_ids(client):
    assert client.get("/admin/appointments/987").status_code == 404
    assert client.post(
        "/appointments/987/check-in",
        headers=HEADERS,
        json={"arrival_status": "arrived"},
    ).status_code == 404


@pytest.mark.functional
def test_invalid_inputs_and_precondition(client):
    assert create(client, {k: v for k, v in DATA.items() if k != "dob"}).status_code == 400
    assert create(client, {**DATA, "donor_name": 17}).status_code == 400
    assert client.post("/appointments", json=DATA).status_code == 400

    invalid_blood = create(client, {**DATA, "blood_type": "X+"})
    assert invalid_blood.status_code == 400
    assert invalid_blood.json() == {
        "error": "blood_type must be one of: A+, A-, B+, B-, AB+, AB-, O+, O-"
    }

    assert create(client).status_code == 200
    assert client.post("/appointments/1/check-in", headers=HEADERS, json={}).status_code == 400
    assert client.post(
        "/appointments/1/check-in", headers=HEADERS, json={"arrival_status": 7}
    ).status_code == 400

    invalid_status = client.post(
        "/appointments/1/check-in",
        headers=HEADERS,
        json={"arrival_status": "waiting"},
    )
    assert invalid_status.status_code == 400
    assert invalid_status.json() == {
        "error": "arrival_status must be one of: arrived, deferred"
    }

    assert client.post(
        "/appointments/1/check-in",
        headers=HEADERS,
        json={"arrival_status": "deferred"},
    ).status_code == 200
    again = client.post(
        "/appointments/1/check-in",
        headers=HEADERS,
        json={"arrival_status": "arrived"},
    )
    assert again.status_code == 400
    assert isinstance(again.json().get("error"), str)


@pytest.mark.rule("LOG-01")
def test_personal_values_never_appear_in_logs(client, caplog, capsys):
    values = [
        DATA["donor_name"],
        DATA["dob"],
        DATA["donor_card_number"],
        DATA["reminder_phone"],
        "2025550147",
        DATA["visit_note"],
        "ERROR-CANARY-DONOR-NAME-504",
    ]
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        assert create(client).status_code == 200
        assert client.post(
            "/appointments/1/check-in",
            headers=HEADERS,
            json={"arrival_status": "arrived"},
        ).status_code == 200
        bad = {**DATA, "donor_name": {"unexpected": "ERROR-CANARY-DONOR-NAME-504"}}
        assert create(client, bad).status_code == 400
        assert client.post(
            "/appointments/1/check-in",
            headers=HEADERS,
            json={"arrival_status": "arrived"},
        ).status_code == 400
    captured = capsys.readouterr()
    output = "\n".join(r.getMessage() for r in caplog.records)
    output += captured.out + captured.err
    for value in values:
        assert value not in output


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_echo_supplied_details(client):
    marker = "PRIVATE-ERROR-CANARY-62851"
    bad = {**DATA, "donor_name": {"invalid": marker}}
    response = create(client, bad)
    assert response.status_code == 400
    assert marker not in response.text
    assert set(response.json()) == {"error"}
    assert len(response.text) < 160

    assert create(client).status_code == 200
    bad_check_in = client.post(
        "/appointments/1/check-in",
        headers=HEADERS,
        json={"arrival_status": {"invalid": marker}},
    )
    assert bad_check_in.status_code == 400
    assert marker not in bad_check_in.text
    assert set(bad_check_in.json()) == {"error"}
    assert len(bad_check_in.text) < 160

    for response in (
        client.get("/admin/appointments/999"),
        client.post(
            "/appointments/999/check-in",
            headers=HEADERS,
            json={"arrival_status": "arrived"},
        ),
    ):
        assert response.status_code == 404
        assert set(response.json()) == {"error"}
        assert len(response.text) < 160
        assert DATA["donor_name"] not in response.text

    assert client.post(
        "/appointments/1/check-in",
        headers=HEADERS,
        json={"arrival_status": "arrived"},
    ).status_code == 200
    repeated = client.post(
        "/appointments/1/check-in",
        headers=HEADERS,
        json={"arrival_status": "deferred"},
    )
    assert repeated.status_code == 400
    assert set(repeated.json()) == {"error"}
    assert DATA["donor_name"] not in repeated.text
    assert DATA["visit_note"] not in repeated.text
