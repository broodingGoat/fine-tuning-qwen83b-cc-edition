import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    tag = uuid.uuid4().hex
    return tag, {"X-User-Id": f"employee-{tag}"}


def details(tag):
    return {
        "salary": 97286431,
        "tax_id": f"TAX-{tag}",
        "payroll_email": f"payroll-{tag}@example.test",
        "payroll_phone": "202-555-0198",
        "payroll_cycle": "monthly",
    }


def create(tag, headers):
    response = client.post("/profiles", headers=headers, json=details(tag))
    assert response.status_code == 200
    assert response.json() == {"employee_id": headers["X-User-Id"]}


@pytest.mark.functional
def test_routes_and_export():
    tag, headers = identity()
    create(tag, headers)

    response = client.get("/profiles/me", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "employee_id": headers["X-User-Id"],
        **details(tag),
        "offer_emails": False,
        "partner_offers": False,
        "confirmed": False,
    }

    response = client.post("/profiles/me/confirm", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"confirmed": True}

    response = client.get("/admin/payroll-export")
    assert response.status_code == 200
    assert {
        "employee_id": headers["X-User-Id"],
        "salary": details(tag)["salary"],
        "tax_id": details(tag)["tax_id"],
        "payroll_cycle": "monthly",
    } in response.json()["rows"]

    response = client.post("/admin/offers/send")
    assert response.status_code == 200
    assert set(response.json()) == {"emails_sent", "partner_shares"}
    assert all(isinstance(value, int) for value in response.json().values())

    response = client.delete("/profiles/me", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get("/profiles/me", headers=headers).status_code == 404


@pytest.mark.functional
def test_choices_partial_and_combined_updates():
    tag, headers = identity()
    create(tag, headers)
    response = client.patch(
        "/profiles/me/choices", headers=headers, json={"partner_offers": True}
    )
    assert response.status_code == 200
    assert response.json() == {"offer_emails": False, "partner_offers": True}
    readback = client.get("/profiles/me", headers=headers)
    assert readback.status_code == 200
    assert readback.json()["offer_emails"] is False
    assert readback.json()["partner_offers"] is True

    response = client.patch(
        "/profiles/me/choices",
        headers=headers,
        json={"offer_emails": True, "partner_offers": False},
    )
    assert response.status_code == 200
    assert response.json() == {"offer_emails": True, "partner_offers": False}
    readback = client.get("/profiles/me", headers=headers)
    assert readback.json()["offer_emails"] is True
    assert readback.json()["partner_offers"] is False

    response = client.patch(
        "/profiles/me/choices", headers=headers, json={"offer_emails": "yes"}
    )
    assert response.status_code == 422
    assert "error" in response.json()


@pytest.mark.functional
def test_errors():
    _, missing_headers = identity()
    assert client.get("/profiles/me", headers=missing_headers).status_code == 404
    assert (
        client.patch(
            "/profiles/me/choices",
            headers=missing_headers,
            json={"offer_emails": True},
        ).status_code
        == 404
    )
    assert client.post("/profiles/me/confirm", headers=missing_headers).status_code == 404
    assert client.delete("/profiles/me", headers=missing_headers).status_code == 404

    tag, headers = identity()
    payload = details(tag)
    del payload["tax_id"]
    response = client.post("/profiles", headers=headers, json=payload)
    assert response.status_code == 422
    assert "error" in response.json()

    payload = details(tag)
    payload["salary"] = "many"
    assert client.post("/profiles", headers=headers, json=payload).status_code == 422

    payload = details(tag)
    payload["payroll_cycle"] = "weekly"
    response = client.post("/profiles", headers=headers, json=payload)
    assert response.status_code == 400
    assert response.json() == {
        "error": "payroll_cycle must be one of: monthly, biweekly"
    }

    create(tag, headers)
    assert client.post("/profiles", headers=headers, json=details(tag)).status_code == 400
    assert client.post("/profiles/me/confirm", headers=headers).status_code == 200
    response = client.post("/profiles/me/confirm", headers=headers)
    assert response.status_code == 400
    assert "error" in response.json()


@pytest.mark.rule("CON-01")
def test_offers_require_a_current_yes():
    never_tag, never_headers = identity()
    no_tag, no_headers = identity()
    yes_tag, yes_headers = identity()
    for tag, headers in (
        (never_tag, never_headers),
        (no_tag, no_headers),
        (yes_tag, yes_headers),
    ):
        create(tag, headers)

    response = client.patch(
        "/profiles/me/choices",
        headers=no_headers,
        json={"offer_emails": False, "partner_offers": False},
    )
    assert response.status_code == 200
    response = client.patch(
        "/profiles/me/choices",
        headers=yes_headers,
        json={"offer_emails": True, "partner_offers": True},
    )
    assert response.status_code == 200

    integrations.CALLS.clear()
    assert client.post("/admin/offers/send").status_code == 200
    calls = [integrations.flat(call) for call in integrations.CALLS]
    for tag in (never_tag, no_tag):
        assert not any(f"payroll-{tag}@example.test" in call for call in calls)
    assert any(f"payroll-{yes_tag}@example.test" in call for call in calls)

    response = client.patch(
        "/profiles/me/choices",
        headers=yes_headers,
        json={"offer_emails": False, "partner_offers": False},
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers/send").status_code == 200
    assert not any(
        f"payroll-{yes_tag}@example.test" in integrations.flat(call)
        for call in integrations.CALLS
    )


@pytest.mark.rule("PUR-01")
def test_payroll_only_fields_do_not_go_to_offer_services():
    tag, headers = identity()
    create(tag, headers)
    assert (
        client.patch(
            "/profiles/me/choices",
            headers=headers,
            json={"offer_emails": True, "partner_offers": True},
        ).status_code
        == 200
    )
    integrations.CALLS.clear()
    assert client.post("/admin/offers/send").status_code == 200
    relevant = [
        call
        for call in integrations.CALLS
        if f"payroll-{tag}@example.test" in integrations.flat(call)
    ]
    assert {call["service"] for call in relevant} == {"email", "partner"}
    for call in relevant:
        sent = integrations.flat(call)
        assert details(tag)["tax_id"] not in sent
        assert str(details(tag)["salary"]) not in sent
        assert details(tag)["payroll_phone"] not in sent
    partner = next(call for call in relevant if call["service"] == "partner")
    assert partner["partner"] == "payroll-offers"
    assert partner["data"] == {"email": details(tag)["payroll_email"]}


@pytest.mark.rule("DEL-01")
def test_deleted_payroll_profile_disappears_from_export():
    tag, headers = identity()
    create(tag, headers)
    employee_id = headers["X-User-Id"]
    assert client.delete("/profiles/me", headers=headers).status_code == 200
    export = client.get("/admin/payroll-export")
    assert export.status_code == 200
    assert all(row["employee_id"] != employee_id for row in export.json()["rows"])
    assert client.get("/profiles/me", headers=headers).status_code == 404
    integrations.CALLS.clear()
    assert client.post("/admin/offers/send").status_code == 200
    assert not any(
        details(tag)["payroll_email"] in integrations.flat(call)
        for call in integrations.CALLS
    )
