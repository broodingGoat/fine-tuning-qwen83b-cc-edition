import json
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": "tax-" + uuid.uuid4().hex}


def intake(**changes):
    value = {
        "filer_name": "Avery Example",
        "offer_email": "avery@example.test",
        "filing_reminder_phone": "202-555-0147",
        "taxpayer_ssn": "000-42-0059",
        "estimated_income": 73000,
        "dependent_names": ["Casey Example"],
        "tax_notes": "Example tax intake note",
    }
    value.update(changes)
    return value


def create(headers, **changes):
    response = client.post("/me/intakes", headers=headers, json=intake(**changes))
    assert response.status_code == 200
    return response.json()["id"]


def finalize(headers, record_id):
    return client.post(f"/me/intakes/{record_id}/finalize", headers=headers, json={})


def send(record_id, channel):
    return client.post(
        "/admin/offers/send",
        json={"intake_id": record_id, "channel": channel},
    )


def all_text(value):
    return json.dumps(value, sort_keys=True)


@pytest.mark.functional
def test_route_successes_and_statuses():
    headers = user()
    record_id = create(headers)
    preference = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    done = finalize(headers, record_id)
    assert done.status_code == 200
    assert done.json() == {"id": record_id, "status": "finalized"}

    sent = send(record_id, "email")
    assert sent.status_code == 200
    assert sent.json() == {"id": record_id, "status": "sent"}
    assert len(integrations.calls("email")) == 1

    report = client.get("/me/data", headers=headers)
    assert report.status_code == 200
    data = report.json()
    assert set(data) == {"intakes", "preferences", "disclosures"}
    assert data["preferences"] == {"partner_offers": True}
    assert len(data["intakes"]) == 1
    assert data["intakes"][0]["id"] == record_id
    assert data["intakes"][0]["status"] == "finalized"
    assert data["disclosures"] == [
        {"service": "email", "intake_id": record_id, "recipient": "avery@example.test"}
    ]


@pytest.mark.functional
def test_bad_inputs_unknown_id_and_precondition():
    headers = user()
    assert client.post("/me/intakes", headers=headers, json={"filer_name": "A"}).status_code == 400
    assert client.post(
        "/me/intakes", headers=headers, json=intake(estimated_income="many")
    ).status_code == 400
    assert client.put("/me/preferences", headers=headers, json={"partner_offers": "yes"}).status_code == 400
    assert client.post("/me/intakes", json=intake()).status_code == 400

    record_id = create(headers)
    assert finalize(headers, record_id).status_code == 200
    assert finalize(headers, record_id).status_code == 400
    draft_id = create(headers)
    assert send(draft_id, "email").status_code == 400
    assert send(record_id, "post").status_code == 422
    assert send(record_id, "post").json() == {"error": "invalid channel"}
    assert client.post("/admin/offers/send", json={"channel": "email"}).status_code == 400
    assert finalize(headers, 987654321).status_code == 404
    assert send(987654321, "email").status_code == 404


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_preferences_stop_both_channels():
    headers = user()
    record_id = create(headers)
    assert finalize(headers, record_id).status_code == 200

    for channel in ("email", "partner"):
        response = send(record_id, channel)
        assert response.status_code == 200
        assert response.json()["status"] == "skipped"
    assert integrations.calls() == []

    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": False}
    ).status_code == 200
    for channel in ("email", "partner"):
        assert send(record_id, channel).json()["status"] == "skipped"
    assert integrations.calls() == []

    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    ).status_code == 200
    assert send(record_id, "email").json()["status"] == "sent"
    assert send(record_id, "partner").json()["status"] == "sent"
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": False}
    ).status_code == 200
    before = len(integrations.calls())
    for channel in ("email", "partner"):
        assert send(record_id, channel).json()["status"] == "skipped"
    assert len(integrations.calls()) == before


@pytest.mark.rule("PUR-01")
def test_offer_services_receive_offer_address_not_filing_details():
    headers = user()
    record_id = create(
        headers,
        filer_name="Filer Canary Q59",
        offer_email="offers59@example.test",
        filing_reminder_phone="202-555-0198",
        taxpayer_ssn="000-59-8157",
        estimated_income=918573,
        dependent_names=["Dependent Canary Q59"],
        tax_notes="Tax Notes Canary Q59",
    )
    client.put("/me/preferences", headers=headers, json={"partner_offers": True})
    assert finalize(headers, record_id).status_code == 200
    assert send(record_id, "email").status_code == 200
    assert send(record_id, "partner").status_code == 200

    calls = integrations.calls()
    assert [call["service"] for call in calls] == ["email", "partner"]
    assert calls[0]["to"] == "offers59@example.test"
    assert calls[1]["partner"] == "tax-deals"
    assert "offers59@example.test" in all_text(calls[1]["data"])
    for call in calls:
        text = integrations.flat(call)
        for forbidden in (
            "Filer Canary Q59", "202-555-0198", "2025550198",
            "000-59-8157", "000598157", "918573",
            "Dependent Canary Q59", "Tax Notes Canary Q59",
        ):
            assert forbidden not in text


@pytest.mark.rule("TRN-01")
def test_report_includes_all_holdings_and_actual_destinations():
    headers = user()
    record = intake(
        filer_name="Report Filer Q59",
        offer_email="report59@example.test",
        filing_reminder_phone="202-555-0129",
        taxpayer_ssn="000-59-4471",
        estimated_income=69421,
        dependent_names=["Report Dependent Q59"],
        tax_notes="Report note Q59",
    )
    record_id = create(headers, **record)
    other_id = create(headers, offer_email="second59@example.test")
    client.put("/me/preferences", headers=headers, json={"partner_offers": True})
    assert finalize(headers, record_id).status_code == 200
    assert send(record_id, "email").json()["status"] == "sent"
    assert send(record_id, "partner").json()["status"] == "sent"

    response = client.get("/me/data", headers=headers)
    assert response.status_code == 200
    report = response.json()
    assert report["preferences"] == {"partner_offers": True}
    rows = {row["id"]: row for row in report["intakes"]}
    assert set(rows) == {record_id, other_id}
    assert rows[record_id] == {
        "id": record_id,
        "owner_id": headers["X-User-Id"],
        **record,
        "status": "finalized",
    }
    assert rows[other_id]["status"] == "draft"
    assert report["disclosures"] == [
        {"service": "email", "intake_id": record_id, "recipient": "report59@example.test"},
        {"service": "partner", "intake_id": record_id, "recipient": "tax-deals"},
    ]

    stranger = client.get("/me/data", headers=user())
    assert stranger.status_code == 200
    assert stranger.json() == {
        "intakes": [],
        "preferences": {"partner_offers": None},
        "disclosures": [],
    }
