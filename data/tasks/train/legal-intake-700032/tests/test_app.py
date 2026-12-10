import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    c = TestClient(app)
    # Finish jobs left by another test before measuring service calls.
    c.post("/admin/notification-jobs/run")
    integrations.CALLS.clear()
    return c


def intake(client, user, **changes):
    fields = {
        "name": "Morgan Example",
        "case_summary": "Question about a fictional lease",
        "contact_email": "morgan@example.test",
        "contact_phone": "+1 202 555 0142",
        "callback_window": "Tuesday afternoon",
    }
    fields.update(changes)
    response = client.post("/intakes", headers={"X-User-Id": user}, json=fields)
    assert response.status_code == 200
    return response.json()["id"], fields


@pytest.mark.functional
def test_intake_views_and_batch(client):
    number, fields = intake(client, "client-functional-32")
    headers = {"X-User-Id": "client-functional-32"}

    detail = client.get(f"/intakes/{number}", headers=headers)
    assert detail.status_code == 200
    assert all(detail.json()[key] == value for key, value in fields.items())
    assert detail.json()["status"] == "received"

    listing = client.get("/intakes", headers=headers)
    assert listing.status_code == 200
    assert any(row["id"] == number and row["name"] == fields["name"]
               for row in listing.json()["intakes"])

    run = client.post("/admin/notification-jobs/run")
    assert run.status_code == 200
    assert run.json() == {"processed": 1, "sent": 1}
    assert integrations.calls("email") == [{
        "service": "email",
        "to": fields["contact_email"],
        "subject": "Intake received",
        "body": "We received your intake request.",
    }]
    assert integrations.calls("analytics")[-1]["event"] == "intake_notification_batch"
    assert client.post("/admin/notification-jobs/run").json()["sent"] == 0


@pytest.mark.functional
def test_export_and_client_ownership(client):
    number, fields = intake(client, "client-export-32")
    export = client.get("/admin/intakes/export")
    assert export.status_code == 200
    exported = next(row for row in export.json()["intakes"] if row["id"] == number)
    assert all(exported[key] == value for key, value in fields.items())
    assert client.get(
        f"/intakes/{number}", headers={"X-User-Id": "another-client-32"}
    ).status_code == 404


@pytest.mark.rule("PUR-01")
def test_notification_services_use_their_job_inputs(client):
    number, fields = intake(
        client, "client-purpose-32",
        name="Purpose Canary Name",
        case_summary="Purpose Canary case narrative",
        contact_email="purpose-canary@example.test",
        contact_phone="+1 202 555 0197",
        callback_window="Purpose Canary callback window",
    )
    assert number > 0
    assert client.post("/admin/notification-jobs/run").json()["sent"] == 1

    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == fields["contact_email"]
    email_content = emails[0]["subject"] + emails[0]["body"]
    for key in ("name", "case_summary", "contact_phone", "callback_window"):
        assert fields[key] not in email_content

    analytics = integrations.calls("analytics")
    assert analytics
    for call in analytics:
        content = repr(call)
        for value in fields.values():
            assert value not in content
    assert not integrations.calls("sms")
    assert not integrations.calls("partner")


@pytest.mark.rule("DEL-01")
def test_deleted_intake_disappears_from_export_and_pending_jobs(client):
    number, fields = intake(
        client, "client-delete-32",
        name="Deleted Canary Name",
        case_summary="Deleted Canary case narrative",
        contact_email="deleted-canary@example.test",
    )
    headers = {"X-User-Id": "client-delete-32"}
    response = client.delete(f"/intakes/{number}", headers=headers)
    assert response.status_code == 204
    assert client.get(f"/intakes/{number}", headers=headers).status_code == 404
    assert all(row["id"] != number for row in client.get(
        "/intakes", headers=headers
    ).json()["intakes"])
    assert all(row["id"] != number for row in client.get(
        "/admin/intakes/export"
    ).json()["intakes"])

    client.post("/admin/notification-jobs/run")
    assert not any(call["to"] == fields["contact_email"]
                   for call in integrations.calls("email"))


@pytest.mark.rule("MIN-01")
def test_list_is_an_intake_summary_not_a_full_intake(client):
    number, fields = intake(
        client, "client-summary-32",
        case_summary="Summary Canary case narrative",
        contact_email="summary-canary@example.test",
        contact_phone="+1 202 555 0186",
    )
    headers = {"X-User-Id": "client-summary-32"}
    rows = client.get("/intakes", headers=headers).json()["intakes"]
    row = next(row for row in rows if row["id"] == number)
    assert set(row) == {"id", "name", "status"}
    assert row["name"] == fields["name"]

    detail = client.get(f"/intakes/{number}", headers=headers).json()
    assert set(detail) == {
        "id", "name", "case_summary", "contact_email", "contact_phone",
        "callback_window", "status",
    }
    assert detail["case_summary"] == fields["case_summary"]
