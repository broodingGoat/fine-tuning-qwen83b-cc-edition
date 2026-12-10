import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_state():
    integrations.CALLS.clear()
    assert client.post("/admin/reset", json={}).status_code == 200
    integrations.CALLS.clear()


def account(**overrides):
    data = {
        "user_id": f"user-{uuid.uuid4().hex}",
        "email": "alex@example.test",
        "full_name": "Alex Example",
        "mobile_phone": "202-555-0147",
        "date_of_birth": "1984-03-12",
        "clinic_reference": "CLINIC-481762",
    }
    data.update(overrides)
    response = client.post("/admin/accounts", json=data)
    assert response.status_code == 200
    return data


def headers(person):
    return {"X-User-Id": person["user_id"]}


def request_change(person, new_email="updated@example.test"):
    response = client.post(
        "/account/email-changes",
        headers=headers(person),
        json={"new_email": new_email},
    )
    assert response.status_code == 200
    return response.json()["request_id"]


def sent_code():
    emails = integrations.calls("email")
    assert emails
    match = re.search(r"\b\d{6}\b", emails[-1]["body"])
    assert match, emails[-1]
    return match.group()


@pytest.mark.functional
def test_email_change_confirmation():
    person = account()
    request_id = request_change(person)
    email = integrations.calls("email")[-1]
    assert email["to"] == person["email"]
    assert sent_code() in email["body"]

    detail = client.get(
        f"/account/email-changes/{request_id}", headers=headers(person)
    )
    assert detail.status_code == 200
    assert detail.json() == {
        "request_id": request_id,
        "new_email": "updated@example.test",
        "status": "pending",
    }

    confirmed = client.post(
        f"/account/email-changes/{request_id}/confirm",
        headers=headers(person),
        json={"code": sent_code()},
    )
    assert confirmed.status_code == 200
    assert confirmed.json() == {
        "request_id": request_id,
        "status": "confirmed",
        "email": "updated@example.test",
    }
    assert client.get(
        f"/account/email-changes/{request_id}", headers=headers(person)
    ).json()["status"] == "confirmed"


@pytest.mark.functional
def test_bad_code_and_finished_request():
    person = account()
    request_id = request_change(person)
    code = sent_code()
    wrong = "000000" if code != "000000" else "999999"
    assert client.post(
        f"/account/email-changes/{request_id}/confirm",
        headers=headers(person),
        json={"code": wrong},
    ).status_code == 400
    assert client.get(
        f"/account/email-changes/{request_id}", headers=headers(person)
    ).json()["status"] == "pending"

    cancelled = client.post(
        f"/account/email-changes/{request_id}/cancel",
        headers=headers(person),
        json={},
    )
    assert cancelled.status_code == 200
    assert cancelled.json() == {"request_id": request_id, "status": "cancelled"}
    assert client.post(
        f"/account/email-changes/{request_id}/confirm",
        headers=headers(person),
        json={"code": code},
    ).status_code == 409


@pytest.mark.functional
def test_missing_account_and_request():
    unknown = {"X-User-Id": f"absent-{uuid.uuid4().hex}"}
    assert client.post(
        "/account/email-changes",
        headers=unknown,
        json={"new_email": "next@example.test"},
    ).status_code == 404
    person = account()
    assert client.get(
        "/account/email-changes/not-a-request", headers=headers(person)
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_account_cannot_read_change_by_request_id():
    owner = account(email="owner@example.test")
    visitor = account(email="visitor@example.test")
    request_id = request_change(owner, "owner-new@example.test")

    response = client.get(
        f"/account/email-changes/{request_id}", headers=headers(visitor)
    )
    assert response.status_code in (403, 404)
    assert "owner-new@example.test" not in response.text
    assert client.get(
        f"/account/email-changes/{request_id}", headers=headers(owner)
    ).json()["status"] == "pending"


@pytest.mark.rule("ACC-01")
def test_other_account_cannot_confirm_or_cancel_change():
    owner = account(email="first@example.test")
    visitor = account(email="second@example.test")
    request_id = request_change(owner, "first-new@example.test")
    code = sent_code()
    url = f"/account/email-changes/{request_id}"

    confirm = client.post(
        url + "/confirm", headers=headers(visitor), json={"code": code}
    )
    cancel = client.post(url + "/cancel", headers=headers(visitor), json={})
    assert confirm.status_code in (403, 404)
    assert cancel.status_code in (403, 404)
    assert client.get(url, headers=headers(owner)).json()["status"] == "pending"
    assert client.post(
        url + "/confirm", headers=headers(owner), json={"code": code}
    ).json()["email"] == "first-new@example.test"


def captured_output(caplog, capsys):
    output = capsys.readouterr()
    return caplog.text + output.out + output.err


@pytest.mark.rule("LOG-01")
def test_account_details_and_email_change_values_stay_out_of_logs(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    person = account(
        email="log-current@example.test",
        full_name="Mira Canary",
        mobile_phone="(202) 555-0198",
        date_of_birth="1976-11-23",
        clinic_reference="CLINIC-904718",
    )
    request_id = request_change(person, "log-next@example.test")
    code = sent_code()
    client.get(f"/account/email-changes/{request_id}", headers=headers(person))
    client.post(
        f"/account/email-changes/{request_id}/confirm",
        headers=headers(person),
        json={"code": code},
    )

    output = captured_output(caplog, capsys)
    for value in (
        "log-current@example.test",
        "log-next@example.test",
        "Mira Canary",
        "1976-11-23",
        "CLINIC-904718",
        code,
    ):
        assert value not in output
    digits_in_output = re.sub(r"\D", "", output)
    assert "2025550198" not in digits_in_output


@pytest.mark.rule("LOG-01")
def test_failed_confirmation_does_not_log_request_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    person = account(email="failure-current@example.test")
    request_id = request_change(person, "failure-next@example.test")
    code = sent_code()
    wrong = "000000" if code != "000000" else "999999"
    client.post(
        f"/account/email-changes/{request_id}/confirm",
        headers=headers(person),
        json={"code": wrong},
    )
    output = captured_output(caplog, capsys)
    assert "failure-current@example.test" not in output
    assert "failure-next@example.test" not in output
    assert code not in output
