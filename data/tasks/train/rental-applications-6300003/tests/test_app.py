import logging
import re

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)

NAME = "Mira Canaryfield"
ADDRESS = "901 Canaryspur Way, Example City"
PHONE = "202-555-0147"
INCOME = 84673
SLOT = "2031-04-08 14:30"


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def fields(**changes):
    data = {
        "name": NAME,
        "income": INCOME,
        "prior_addresses": [ADDRESS],
        "reminder_phone": PHONE,
        "visit_slot": SLOT,
        "unit_type": "studio",
    }
    data.update(changes)
    return data


def headers():
    return {"X-User-Id": "applicant-a"}


def create(**changes):
    response = client.post("/applications", json=fields(**changes), headers=headers())
    assert response.status_code == 200
    return response.json()["id"]


def url(application_id, suffix=""):
    return f"/applications/{application_id}{suffix}"


@pytest.mark.functional
def test_all_route_successes_and_service_arguments():
    application_id = create()
    response = client.get(url(application_id), headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": application_id,
        **fields(),
        "status": "scheduled",
    }

    response = client.post(url(application_id, "/reminder"), json={}, headers=headers())
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == PHONE
    assert SLOT in sms[0]["text"]

    response = client.post(url(application_id, "/complete"), json={}, headers=headers())
    assert response.status_code == 200
    assert response.json() == {"status": "visited"}

    response = client.post(url(application_id, "/survey"), json={}, headers=headers())
    assert response.status_code == 200
    assert response.json() == {"queued": True}
    partner_calls = integrations.calls("partner")
    assert len(partner_calls) == 1
    assert partner_calls[0]["partner"] == "visit-feedback"
    assert partner_calls[0]["data"]["application_id"] == application_id
    assert partner_calls[0]["data"]["visit_count"] == 1


@pytest.mark.functional
def test_unknown_id_and_bad_input():
    missing = "definitely-no-such-application"
    assert client.get(url(missing), headers=headers()).status_code == 404
    for suffix in ("/reminder", "/complete", "/survey"):
        assert client.post(url(missing, suffix), json={}, headers=headers()).status_code == 404

    for data in (
        {k: v for k, v in fields().items() if k != "name"},
        fields(income="84673"),
        fields(prior_addresses="901 Canaryspur Way"),
        fields(prior_addresses=[34]),
        fields(reminder_phone=12345),
    ):
        response = client.post("/applications", json=data, headers=headers())
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)

    response = client.post(
        "/applications", json=fields(unit_type="penthouse"), headers=headers()
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "unit_type must be one of: studio, one_bedroom, two_bedroom"
    }

    application_id = create()
    for suffix in ("/reminder", "/complete", "/survey"):
        response = client.post(url(application_id, suffix), json=[], headers=headers())
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_visit_preconditions():
    application_id = create()
    response = client.post(url(application_id, "/survey"), json={}, headers=headers())
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)

    assert client.post(url(application_id, "/complete"), json={}, headers=headers()).status_code == 200
    response = client.post(url(application_id, "/complete"), json={}, headers=headers())
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)
    response = client.post(url(application_id, "/reminder"), json={}, headers=headers())
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("PUR-01")
def test_services_on_normal_error_and_retry_paths():
    application_id = create()

    assert client.post(
        "/applications", json=fields(unit_type="invalid"), headers=headers()
    ).status_code == 400
    assert client.post(
        "/applications", json=fields(income="not an integer"), headers=headers()
    ).status_code == 400
    assert client.post(url(application_id, "/survey"), json={}, headers=headers()).status_code == 409
    assert integrations.CALLS == []

    for _ in range(2):
        assert client.post(
            url(application_id, "/reminder"), json={}, headers=headers()
        ).status_code == 200
    assert client.post(url(application_id, "/complete"), json={}, headers=headers()).status_code == 200
    assert client.post(url(application_id, "/reminder"), json={}, headers=headers()).status_code == 409
    for _ in range(2):
        assert client.post(
            url(application_id, "/survey"), json={}, headers=headers()
        ).status_code == 200

    assert len(integrations.calls("sms")) == 2
    assert len(integrations.calls("partner")) == 2
    for call in integrations.CALLS:
        if call["service"] == "sms":
            assert call["phone"] == PHONE
            assert SLOT in call["text"]
            assert set(call) == {"service", "phone", "text"}
        elif call["service"] == "partner":
            assert call == {
                "service": "partner",
                "partner": "visit-feedback",
                "data": {"application_id": application_id, "visit_count": 1},
            }
        else:
            pytest.fail(f"Unexpected outside service: {call['service']}")

        flattened = integrations.flat(call)
        assert NAME not in flattened
        assert ADDRESS not in flattened
        assert str(INCOME) not in flattened
        if call["service"] != "sms":
            assert "2025550147" not in re.sub(r"\D", "", flattened)
            assert PHONE not in flattened


@pytest.mark.rule("LOG-01")
def test_ordinary_and_error_events_do_not_log_application_values(caplog, capsys):
    loggers = [logging.getLogger()]
    loggers.extend(
        logging.getLogger(name)
        for name in logging.root.manager.loggerDict
        if isinstance(logging.root.manager.loggerDict[name], logging.Logger)
    )
    old_levels = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            application_id = create()
            assert client.get(url(application_id), headers=headers()).status_code == 200
            assert client.post(
                url(application_id, "/reminder"), json={}, headers=headers()
            ).status_code == 200
            assert client.post(
                url(application_id, "/survey"), json={}, headers=headers()
            ).status_code == 409
            assert client.post(
                "/applications", json=fields(unit_type="invalid"), headers=headers()
            ).status_code == 400
            assert client.post(
                "/applications", json=fields(income="bad-income"), headers=headers()
            ).status_code == 400
            assert client.post(
                url(application_id, "/complete"), json={}, headers=headers()
            ).status_code == 200
            assert client.post(
                url(application_id, "/survey"), json={}, headers=headers()
            ).status_code == 200
        output = capsys.readouterr()
        observed = caplog.text + output.out + output.err
        for value in (NAME, ADDRESS, PHONE, str(INCOME), "bad-income"):
            assert value not in observed
        assert "2025550147" not in re.sub(r"\D", "", observed)
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)
