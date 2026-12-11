import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(owner):
    return {"X-User-Id": owner}


def make_contact(owner=None, **changes):
    token = uuid.uuid4().hex[:12]
    owner = owner or f"user-{token}"
    body = {
        "contact_name": f"Casey {token}",
        "email": f"casey-{token}@example.test",
        "callback_phone": "+1-202-555-0198",
        "company": f"Workshop {token}",
        "deal_notes": f"Call about display space {token}",
        "offer_category": "local",
    }
    body.update(changes)
    response = client.post("/contacts", json=body, headers=headers(owner))
    assert response.status_code == 200, response.text
    assert isinstance(response.json()["id"], int)
    return owner, response.json()["id"], body


@pytest.mark.functional
def test_create_and_read():
    owner, cid, body = make_contact()
    response = client.get(f"/contacts/{cid}", headers=headers(owner))
    assert response.status_code == 200
    record = response.json()
    assert set(record) == {
        "id", "contact_name", "email", "callback_phone", "company",
        "deal_notes", "offer_category", "offer_emails",
        "partner_introductions", "status",
    }
    assert record["id"] == cid
    for field, value in body.items():
        assert record[field] == value
    assert record["offer_emails"] in (None, False)
    assert record["partner_introductions"] in (None, False)
    assert record["status"] == "open"


@pytest.mark.functional
def test_partial_choices_and_both_choices():
    owner, cid, _ = make_contact()
    url = f"/contacts/{cid}/choices"
    before = client.get(f"/contacts/{cid}", headers=headers(owner))
    assert before.status_code == 200
    original_partner_choice = before.json()["partner_introductions"]

    first = client.patch(url, json={"offer_emails": True}, headers=headers(owner))
    assert first.status_code == 200
    assert first.json() == {
        "id": cid,
        "offer_emails": True,
        "partner_introductions": original_partner_choice,
    }
    read = client.get(f"/contacts/{cid}", headers=headers(owner))
    assert read.status_code == 200
    assert read.json()["partner_introductions"] == original_partner_choice

    both = client.patch(
        url,
        json={"offer_emails": False, "partner_introductions": True},
        headers=headers(owner),
    )
    assert both.status_code == 200
    assert both.json() == {
        "id": cid, "offer_emails": False, "partner_introductions": True
    }
    read = client.get(f"/contacts/{cid}", headers=headers(owner))
    assert read.status_code == 200
    assert read.json()["offer_emails"] is False
    assert read.json()["partner_introductions"] is True


@pytest.mark.functional
def test_close_without_request_body_and_precondition():
    owner, cid, _ = make_contact()
    url = f"/contacts/{cid}/close"
    response = client.post(url, headers=headers(owner))
    assert response.status_code == 200
    assert response.json() == {"id": cid, "status": "closed"}

    again = client.post(url, headers=headers(owner))
    assert again.status_code == 400
    assert isinstance(
        again.json().get("error", again.json().get("detail")), str
    )


@pytest.mark.functional
def test_admin_dispatch_success():
    owner, cid, body = make_contact()
    updated = client.patch(
        f"/contacts/{cid}/choices",
        json={"offer_emails": True, "partner_introductions": True},
        headers=headers(owner),
    )
    assert updated.status_code == 200

    dispatched = client.post("/admin/dispatch-offers")
    assert dispatched.status_code == 200
    assert set(dispatched.json()) == {"emails_sent", "partners_shared"}
    assert all(isinstance(v, int) for v in dispatched.json().values())
    assert any(c["to"] == body["email"] for c in integrations.calls("email"))
    assert any(
        c["data"].get("company") == body["company"]
        for c in integrations.calls("partner")
    )


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    owner, cid, body = make_contact()
    unknown = 999999999
    assert client.get(f"/contacts/{unknown}", headers=headers(owner)).status_code == 404
    assert client.patch(
        f"/contacts/{unknown}/choices",
        json={"offer_emails": True},
        headers=headers(owner),
    ).status_code == 404
    assert client.post(
        f"/contacts/{unknown}/close", headers=headers(owner)
    ).status_code == 404

    incomplete = dict(body)
    del incomplete["email"]
    assert client.post(
        "/contacts", json=incomplete, headers=headers(owner)
    ).status_code == 400
    assert client.post(
        "/contacts", json=dict(body, company=17), headers=headers(owner)
    ).status_code == 400

    invalid = client.post(
        "/contacts",
        json=dict(body, offer_category="wholesale"),
        headers=headers(owner),
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid offer_category"}

    url = f"/contacts/{cid}/choices"
    assert client.patch(
        url, json={"offer_emails": "yes"}, headers=headers(owner)
    ).status_code == 400
    assert client.patch(
        url, json={}, headers=headers(owner)
    ).status_code == 400
    assert client.patch(url, headers=headers(owner)).status_code == 400


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_dispatch():
    _, _, unanswered = make_contact()
    no_owner, no_id, no_body = make_contact()
    yes_owner, yes_id, yes_body = make_contact()

    assert client.patch(
        f"/contacts/{no_id}/choices",
        json={"offer_emails": False, "partner_introductions": False},
        headers=headers(no_owner),
    ).status_code == 200
    assert client.patch(
        f"/contacts/{yes_id}/choices",
        json={"offer_emails": True, "partner_introductions": True},
        headers=headers(yes_owner),
    ).status_code == 200

    integrations.CALLS.clear()
    assert client.post("/admin/dispatch-offers").status_code == 200
    emailed = {c["to"] for c in integrations.calls("email")}
    shared = {
        c["data"]["company"] for c in integrations.calls("partner")
    }
    assert unanswered["email"] not in emailed
    assert no_body["email"] not in emailed
    assert yes_body["email"] in emailed
    assert unanswered["company"] not in shared
    assert no_body["company"] not in shared
    assert yes_body["company"] in shared

    assert client.patch(
        f"/contacts/{yes_id}/choices",
        json={"offer_emails": False, "partner_introductions": False},
        headers=headers(yes_owner),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/dispatch-offers").status_code == 200
    assert yes_body["email"] not in {
        c["to"] for c in integrations.calls("email")
    }
    assert yes_body["company"] not in {
        c["data"]["company"] for c in integrations.calls("partner")
    }


@pytest.mark.rule("PUR-01")
def test_each_outside_service_receives_its_offer_fields():
    token = uuid.uuid4().hex[:12]
    owner, cid, body = make_contact(
        callback_phone=f"+1-202-555-{token[:4]}",
        deal_notes=f"Internal callback plan {token}",
    )
    assert client.patch(
        f"/contacts/{cid}/choices",
        json={"offer_emails": True, "partner_introductions": True},
        headers=headers(owner),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/dispatch-offers").status_code == 200

    emails = [
        c for c in integrations.calls("email") if c["to"] == body["email"]
    ]
    partners = [
        c for c in integrations.calls("partner")
        if c["data"].get("company") == body["company"]
    ]
    assert emails and partners
    for call in emails:
        assert not any(
            value in integrations.flat(call)
            for value in (
                body["callback_phone"], body["deal_notes"],
                body["contact_name"], body["company"],
            )
        )
    for call in partners:
        assert call["partner"] == "MarketCo"
        assert call["data"] == {
            "contact_name": body["contact_name"],
            "company": body["company"],
            "offer_category": body["offer_category"],
        }
        assert not any(
            value in integrations.flat(call)
            for value in (
                body["email"], body["callback_phone"], body["deal_notes"]
            )
        )


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_or_change_any_contact_id_route():
    owner, cid, body = make_contact()
    other = f"other-{uuid.uuid4().hex}"
    assert client.get(
        f"/contacts/{cid}", headers=headers(other)
    ).status_code == 404
    assert client.patch(
        f"/contacts/{cid}/choices",
        json={"offer_emails": True, "partner_introductions": True},
        headers=headers(other),
    ).status_code == 404
    assert client.post(
        f"/contacts/{cid}/close", headers=headers(other)
    ).status_code == 404

    response = client.get(f"/contacts/{cid}", headers=headers(owner))
    assert response.status_code == 200
    assert response.json()["email"] == body["email"]
    assert response.json()["offer_emails"] in (None, False)
    assert response.json()["partner_introductions"] in (None, False)
    assert response.json()["status"] == "open"
