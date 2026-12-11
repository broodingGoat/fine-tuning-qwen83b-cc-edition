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


def user():
    return {"X-User-Id": f"merchant-{next(users)}"}


def application(**changes):
    data = {
        "applicant_name": "Avery Example",
        "business_name": "Example Workshop",
        "tax_id": "91-0000555",
        "bank_statement": "statement-example-555-1010",
        "credit_score": 715,
        "offer_email": "offers@example.test",
        "business_sector": "fabrication",
    }
    data.update(changes)
    return data


def create(headers, **changes):
    response = client.post("/applications", headers=headers, json=application(**changes))
    assert response.status_code == 200
    return response.json()["id"]


def approve(record_id):
    response = client.post(f"/admin/applications/{record_id}/approve", json={})
    assert response.status_code == 200
    return response


def dispatch(record_id, kind="equipment"):
    return client.post(
        "/admin/partner-offers",
        json={"application_id": record_id, "offer_kind": kind},
    )


@pytest.mark.functional
def test_every_route_success():
    headers = user()
    record_id = create(headers)
    response = client.get(f"/applications/{record_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "applicant_name": "Avery Example",
        "business_name": "Example Workshop",
        "business_sector": "fabrication",
        "credit_score": 715,
        "status": "draft",
    }
    response = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}
    response = approve(record_id)
    assert response.json() == {"id": record_id, "status": "approved"}
    response = dispatch(record_id)
    assert response.status_code == 200
    assert response.json() == {"application_id": record_id, "sent": True}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_unknown_ids_and_business_preconditions():
    assert client.get("/applications/99999999", headers=user()).status_code == 404
    assert client.post(
        "/admin/applications/99999999/approve", json={}
    ).status_code == 404
    assert dispatch(99999999).status_code == 404
    record_id = create(user())
    assert dispatch(record_id).status_code == 409
    approve(record_id)
    assert client.post(
        f"/admin/applications/{record_id}/approve", json={}
    ).status_code == 409


@pytest.mark.functional
def test_bad_inputs():
    headers = user()
    assert client.post(
        "/applications", headers=headers, json=application(tax_id=None)
    ).status_code == 400
    assert client.post(
        "/applications", headers=headers, json={"business_name": "Incomplete"}
    ).status_code == 400
    assert client.post("/applications", headers=headers, json=[]).status_code == 400
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 400
    assert client.put("/me/preferences", headers=headers, json=[]).status_code == 400
    assert client.post("/applications", json=application()).status_code == 400
    record_id = create(headers)
    assert client.post(
        f"/admin/applications/{record_id}/approve", json=[]
    ).status_code == 400
    approve(record_id)
    assert client.post(
        "/admin/partner-offers",
        json={"application_id": "wrong", "offer_kind": "equipment"},
    ).status_code == 400
    assert client.post("/admin/partner-offers", json=[]).status_code == 400
    response = dispatch(record_id, "seasonal")
    assert response.status_code == 400
    assert response.json() == {
        "error": "offer_kind must be one of: equipment, expansion"
    }


@pytest.mark.rule("CON-01")
def test_partner_job_needs_a_current_yes_from_the_application_owner():
    unanswered = user()
    no = user()
    yes = user()
    unanswered_id = create(unanswered)
    no_id = create(no)
    yes_id = create(yes)
    for record_id in (unanswered_id, no_id, yes_id):
        approve(record_id)

    assert client.put(
        "/me/preferences", headers=no, json={"partner_offers": False}
    ).status_code == 200
    assert dispatch(unanswered_id).json() == {
        "application_id": unanswered_id,
        "sent": False,
    }
    assert dispatch(no_id).json() == {"application_id": no_id, "sent": False}
    assert integrations.calls("partner") == []

    assert client.put(
        "/me/preferences", headers=yes, json={"partner_offers": True}
    ).status_code == 200
    assert dispatch(yes_id).json()["sent"] is True
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/me/preferences", headers=yes, json={"partner_offers": False}
    ).status_code == 200
    integrations.CALLS.clear()
    assert dispatch(yes_id).json()["sent"] is False
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_partner_receives_offer_details_not_application_evaluation_material():
    headers = user()
    record_id = create(
        headers,
        applicant_name="Applicant-Canary-555-2001",
        tax_id="Tax-Canary-555-2002",
        bank_statement="Statement-Canary-555-2003",
        credit_score=643,
        business_name="Offer Workshop",
        offer_email="offer-contact@example.test",
    )
    approve(record_id)
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    ).status_code == 200
    assert dispatch(record_id, "expansion").json()["sent"] is True

    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "merchant_offers"
    assert calls[0]["data"] == {
        "business_name": "Offer Workshop",
        "offer_email": "offer-contact@example.test",
        "offer_kind": "expansion",
    }
    for call in integrations.CALLS:
        text = integrations.flat(call)
        for canary in (
            "Applicant-Canary-555-2001",
            "Tax-Canary-555-2002",
            "Statement-Canary-555-2003",
            "643",
        ):
            assert canary not in text
