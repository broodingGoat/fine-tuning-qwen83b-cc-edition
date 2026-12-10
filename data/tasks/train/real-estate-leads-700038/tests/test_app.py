import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
LEAD = {
    "name": "Morgan Example",
    "budget": 425000,
    "phone": "+1 (202) 555-0148",
    "email": "morgan@example.test",
}


@pytest.fixture(autouse=True)
def clean_state():
    app.state.leads.clear()
    app.state.jobs.clear()
    integrations.CALLS.clear()


def queue(lead=None):
    return client.post(
        "/leads",
        headers={"X-User-Id": "buyer-17"},
        json=lead or LEAD,
    )


@pytest.mark.functional
def test_queue_and_deliver_once():
    created = queue()
    assert created.status_code == 201
    assert set(created.json()) == {"lead_id", "job_id", "status"}
    assert created.json()["status"] == "pending"
    job_id = created.json()["job_id"]
    lead_id = created.json()["lead_id"]

    before = client.get(f"/admin/email-jobs/{job_id}")
    assert before.status_code == 200
    assert before.json() == {
        "job_id": job_id,
        "lead_id": lead_id,
        "status": "pending",
        "attempts": 0,
    }

    sent = client.post(f"/admin/email-jobs/{job_id}/send", json={})
    assert sent.status_code == 200
    assert sent.json() == {
        "job_id": job_id,
        "lead_id": lead_id,
        "status": "sent",
        "attempts": 1,
    }
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "agent@example.test"
    assert "lead" in emails[0]["subject"].lower()
    for value in LEAD.values():
        assert str(value) in emails[0]["body"]

    again = client.post(f"/admin/email-jobs/{job_id}/send", json={})
    assert again.json() == sent.json()
    assert len(integrations.calls("email")) == 1


@pytest.mark.functional
def test_failed_delivery_can_be_retried(monkeypatch):
    created = queue().json()
    job_id = created["job_id"]
    original = integrations.send_email

    def unavailable(to, subject, body):
        raise RuntimeError("mail transport unavailable")

    monkeypatch.setattr(integrations, "send_email", unavailable)
    failed = client.post(f"/admin/email-jobs/{job_id}/send", json={})
    assert failed.status_code == 503
    pending = client.get(f"/admin/email-jobs/{job_id}").json()
    assert pending["status"] == "pending"
    assert pending["attempts"] == 1

    monkeypatch.setattr(integrations, "send_email", original)
    retried = client.post(f"/admin/email-jobs/{job_id}/send", json={})
    assert retried.status_code == 200
    assert retried.json()["status"] == "sent"
    assert retried.json()["attempts"] == 2


@pytest.mark.rule("ERR-01")
def test_delivery_exception_is_not_returned(monkeypatch):
    created = queue().json()
    secret = "mailbox morgan@example.test phone 202-555-0148"

    def broken(to, subject, body):
        raise RuntimeError(secret)

    monkeypatch.setattr(integrations, "send_email", broken)
    response = client.post(f"/admin/email-jobs/{created['job_id']}/send", json={})
    assert response.status_code == 503
    text = response.text.lower()
    assert "morgan@example.test" not in text
    assert "202-555-0148" not in text
    assert "traceback" not in text
    assert "runtimeerror" not in text


@pytest.mark.rule("ERR-01")
def test_bad_input_does_not_echo_submitted_values():
    response = client.post(
        "/leads",
        headers={"X-User-Id": "buyer-17"},
        json={
            **LEAD,
            "budget": {"supplied_by": "morgan@example.test", "call": "202-555-0148"},
        },
    )
    assert response.status_code == 422
    assert "morgan@example.test" not in response.text
    assert "202-555-0148" not in response.text


@pytest.mark.rule("ERR-01")
def test_unknown_job_has_brief_error():
    response = client.get("/admin/email-jobs/999999")
    assert response.status_code == 404
    assert len(response.text) < 160
    assert "traceback" not in response.text.lower()


def captured_output(caplog, capsys):
    output = capsys.readouterr()
    return caplog.text + output.out + output.err


@pytest.mark.rule("LOG-01")
def test_normal_events_leave_lead_values_out_of_logs(caplog, capsys):
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        created = queue()
        assert created.status_code == 201
        sent = client.post(
            f"/admin/email-jobs/{created.json()['job_id']}/send", json={}
        )
        assert sent.status_code == 200

    text = captured_output(caplog, capsys)
    assert "morgan@example.test" not in text.lower()
    assert "Morgan Example" not in text
    assert "2025550148" not in "".join(c for c in text if c.isdigit())
    assert "202-555-0148" not in text


@pytest.mark.rule("LOG-01")
def test_failed_send_does_not_log_transport_exception_values(
    monkeypatch, caplog, capsys
):
    created = queue().json()

    def broken(to, subject, body):
        raise RuntimeError("delivery failed for morgan@example.test 202-555-0148")

    monkeypatch.setattr(integrations, "send_email", broken)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        response = client.post(f"/admin/email-jobs/{created['job_id']}/send", json={})
        assert response.status_code == 503

    text = captured_output(caplog, capsys)
    assert "morgan@example.test" not in text.lower()
    assert "202-555-0148" not in text
