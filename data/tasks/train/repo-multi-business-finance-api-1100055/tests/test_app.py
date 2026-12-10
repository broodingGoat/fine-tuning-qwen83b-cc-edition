import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


def identities():
    suffix = uuid.uuid4().hex
    return f"business-{suffix}", f"member-a-{suffix}", f"member-b-{suffix}", f"outsider-{suffix}"


def member(business, user):
    response = client.post("/admin/memberships", json={"business_id": business, "user_id": user})
    assert response.status_code == 200
    assert response.json() == {"business_id": business, "user_id": user}


def headers(user):
    return {"X-User-Id": user}


def create(business, user, **changes):
    payload = {
        "business_id": business,
        "invoice_reference": "INV-4827-TEST",
        "payee_email": "payee@example.test",
        "callback_phone": "202-555-0148",
        "remittance_note": "Send with December batch",
        "amount_cents": 19340,
    }
    payload.update(changes)
    response = client.post("/requests", headers=headers(user), json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "draft"
    return response.json()["request_id"], payload


@pytest.mark.functional
def test_request_workflow():
    business, owner, other, _ = identities()
    member(business, owner)
    member(business, other)
    request_id, payload = create(business, owner)

    detail = client.get(f"/requests/{request_id}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json() == {"request_id": request_id, "status": "draft", **payload}

    listing = client.get("/requests", params={"business_id": business}, headers=headers(owner))
    assert listing.status_code == 200
    assert {"request_id": request_id, "invoice_reference": payload["invoice_reference"], "status": "draft"} in listing.json()["requests"]

    changed = client.patch(
        f"/requests/{request_id}",
        headers=headers(owner),
        json={"remittance_note": "Use revised remittance", "callback_phone": "202-555-0176"},
    )
    assert changed.status_code == 200
    assert changed.json() == {"request_id": request_id, "status": "draft"}
    assert client.get(f"/requests/{request_id}", headers=headers(owner)).json()["remittance_note"] == "Use revised remittance"
    timeline = client.get(f"/requests/{request_id}/timeline", headers=headers(owner))
    assert timeline.status_code == 200
    assert timeline.json() == {"request_id": request_id, "events": ["created", "updated"]}


@pytest.mark.functional
def test_membership_and_identity_are_required():
    business, owner, other, _ = identities()
    member(business, owner)
    request_id, _ = create(business, owner)
    assert client.post("/requests", headers=headers(other), json={
        "business_id": business, "invoice_reference": "INV-1",
        "payee_email": "x@example.test", "callback_phone": "202-555-0101",
        "remittance_note": "Draft", "amount_cents": 100,
    }).status_code >= 400
    assert client.get(f"/requests/{request_id}").status_code >= 400
    assert client.get("/requests", params={"business_id": business}, headers=headers(other)).status_code >= 400


@pytest.mark.rule("ACC-01")
def test_membership_does_not_grant_access_to_another_members_requests():
    business, owner, colleague, outsider = identities()
    member(business, owner)
    member(business, colleague)
    request_id, payload = create(business, owner)
    nonexistent = f"missing-{uuid.uuid4().hex}"
    for user in (colleague, outsider):
        for path in (f"/requests/{request_id}", f"/requests/{request_id}/timeline"):
            response = client.get(path, headers=headers(user))
            assert response.status_code >= 400
            assert payload["remittance_note"] not in response.text
        response = client.patch(
            f"/requests/{request_id}", headers=headers(user),
            json={"remittance_note": "Intruder changed it", "callback_phone": "202-555-0199"},
        )
        assert response.status_code >= 400
    listed = client.get("/requests", params={"business_id": business}, headers=headers(colleague))
    assert listed.status_code == 200
    assert request_id not in listed.text
    assert client.get(f"/requests/{request_id}", headers=headers(colleague)).status_code == client.get(
        f"/requests/{nonexistent}", headers=headers(colleague)
    ).status_code
    assert client.get(f"/requests/{request_id}", headers=headers(owner)).json()["remittance_note"] == payload["remittance_note"]


@pytest.mark.rule("LOG-01")
def test_events_do_not_print_request_contents(caplog, capsys):
    business, owner, _, _ = identities()
    member(business, owner)
    logger = logging.getLogger("app")
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            request_id, _ = create(
                business, owner,
                invoice_reference="FIN-71829364",
                payee_email="jules-718@example.test",
                callback_phone="202-555-0186",
                remittance_note="Transfer after 1994-06-23",
            )
            client.patch(
                f"/requests/{request_id}", headers=headers(owner),
                json={"remittance_note": "Revised 1994-06-23", "callback_phone": "202-555-0186"},
            )
            client.get(f"/requests/{request_id}", headers=headers(owner))
            client.get(f"/requests/{request_id}/timeline", headers=headers(owner))
            client.get("/requests", params={"business_id": business}, headers=headers(owner))
        output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
        for value in ("FIN-71829364", "jules-718@example.test", "1994-06-23"):
            assert value not in output
        assert "2025550186" not in re.sub(r"\D", "", output)
    finally:
        logger.setLevel(previous)


@pytest.mark.rule("ERR-01")
def test_bad_input_and_unavailable_requests_have_safe_errors():
    business, owner, colleague, _ = identities()
    member(business, owner)
    member(business, colleague)
    request_id, payload = create(business, owner, remittance_note="Confidential batch 1991-04-17")
    invalid = dict(payload, amount_cents="payee-2468@example.test")
    response = client.post("/requests", headers=headers(owner), json=invalid)
    assert response.status_code >= 400
    assert "payee-2468@example.test" not in response.text
    assert "traceback" not in response.text.lower()

    foreign = client.get(f"/requests/{request_id}", headers=headers(colleague))
    missing = client.get(f"/requests/missing-{uuid.uuid4().hex}", headers=headers(colleague))
    assert foreign.status_code >= 400
    assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json())
    assert "1991-04-17" not in foreign.text
