import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": str(uuid.uuid4())}


def contact(tag, headers):
    return client.put(
        "/me/contact",
        headers=headers,
        json={
            "contact_email": f"{tag}@example.test",
            "review_alert_phone": "202-555-0147",
        },
    )


def review(headers, tag):
    return client.post(
        "/me/reviews",
        headers=headers,
        json={
            "account_number": f"ACCT-{tag}-90317",
            "counterparty_name": f"Counterparty {tag}",
            "counterparty_account": f"DEST-{tag}-64120",
            "amount_cents": 48275,
            "review_note": f"Review note {tag}",
        },
    )


def partner_emails():
    return [
        str(call.get("data", {}).get("contact_email", ""))
        for call in integrations.calls("partner")
    ]


@pytest.mark.functional
def test_routes_and_success_statuses():
    headers = identity()
    tag = uuid.uuid4().hex
    email = f"{tag}@example.test"

    r = contact(tag, headers)
    assert r.status_code == 200
    assert r.json() == {
        "contact_email": email,
        "review_alert_phone": "202-555-0147",
    }

    r = review(headers, tag)
    assert r.status_code == 200
    assert set(r.json()) == {"id"}
    review_id = r.json()["id"]

    r = client.get(f"/me/reviews/{review_id}", headers=headers)
    assert r.status_code == 200
    assert r.json() == {
        "id": review_id,
        "account_number": f"ACCT-{tag}-90317",
        "counterparty_name": f"Counterparty {tag}",
        "counterparty_account": f"DEST-{tag}-64120",
        "amount_cents": 48275,
        "review_note": f"Review note {tag}",
        "status": "open",
    }

    r = client.patch(
        f"/me/reviews/{review_id}", headers=headers, json={"status": "resolved"}
    )
    assert r.status_code == 200
    assert r.json() == {"id": review_id, "status": "resolved"}

    r = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert r.status_code == 200
    assert r.json() == {"partner_offers": True}

    r = client.post("/admin/partner-offers", json={"partner": "cashback_hub"})
    assert r.status_code == 200
    assert set(r.json()) == {"sent"}
    assert isinstance(r.json()["sent"], int)
    assert email in partner_emails()

    r = client.get("/me/data", headers=headers)
    assert r.status_code == 200
    assert set(r.json()) == {"contact", "reviews", "preferences", "disclosures"}
    assert isinstance(r.json()["reviews"], list)
    assert isinstance(r.json()["disclosures"], list)


@pytest.mark.functional
def test_unknown_id_invalid_input_bad_choice_and_closed_review():
    headers = identity()
    missing = 999999999
    assert client.get(f"/me/reviews/{missing}", headers=headers).status_code == 404
    assert client.patch(
        f"/me/reviews/{missing}", headers=headers, json={"status": "open"}
    ).status_code == 404

    assert client.put(
        "/me/contact", headers=headers, json={"contact_email": 123}
    ).status_code == 422
    assert client.post(
        "/me/reviews",
        headers=headers,
        json={
            "account_number": "ACCT-123",
            "counterparty_name": "Example",
            "counterparty_account": "DEST-456",
            "amount_cents": "not an integer",
            "review_note": "Example",
        },
    ).status_code == 422
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 422
    assert client.post("/admin/partner-offers", json={}).status_code == 422

    review_id = review(headers, uuid.uuid4().hex).json()["id"]
    r = client.patch(
        f"/me/reviews/{review_id}", headers=headers, json={"status": "queued"}
    )
    assert r.status_code == 400
    assert r.json() == {"error": "status must be one of: open, resolved"}
    assert client.patch(
        f"/me/reviews/{review_id}", headers=headers, json={}
    ).status_code == 422

    r = client.post("/admin/partner-offers", json={"partner": "elsewhere"})
    assert r.status_code == 400
    assert r.json() == {
        "error": "partner must be one of: cashback_hub, merchant_deals"
    }

    assert client.patch(
        f"/me/reviews/{review_id}", headers=headers, json={"status": "resolved"}
    ).status_code == 200
    r = client.patch(
        f"/me/reviews/{review_id}", headers=headers, json={"status": "open"}
    )
    assert r.status_code == 400
    assert r.json() == {"error": "review already resolved"}


@pytest.mark.rule("CON-01")
def test_no_answer_no_choice_and_immediate_withdrawal():
    unanswered, declined, accepted = identity(), identity(), identity()
    tags = [uuid.uuid4().hex for _ in range(3)]
    for headers, tag in zip((unanswered, declined, accepted), tags):
        assert contact(tag, headers).status_code == 200

    assert client.put(
        "/me/preferences", headers=declined, json={"partner_offers": False}
    ).status_code == 200
    assert client.put(
        "/me/preferences", headers=accepted, json={"partner_offers": True}
    ).status_code == 200

    assert client.post(
        "/admin/partner-offers", json={"partner": "cashback_hub"}
    ).status_code == 200
    emails = partner_emails()
    assert f"{tags[0]}@example.test" not in emails
    assert f"{tags[1]}@example.test" not in emails
    assert f"{tags[2]}@example.test" in emails

    assert client.put(
        "/me/preferences", headers=accepted, json={"partner_offers": False}
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post(
        "/admin/partner-offers", json={"partner": "merchant_deals"}
    ).status_code == 200
    assert all(f"{tag}@example.test" not in partner_emails() for tag in tags)


@pytest.mark.rule("PUR-01")
def test_partner_offer_does_not_reuse_review_or_alert_details():
    headers = identity()
    tag = uuid.uuid4().hex
    email = f"{tag}@example.test"
    phone = "202-555-0198"
    assert client.put(
        "/me/contact",
        headers=headers,
        json={"contact_email": email, "review_alert_phone": phone},
    ).status_code == 200

    details = {
        "account_number": f"ACCT-{tag}-802464",
        "counterparty_name": f"Counterparty-{tag}",
        "counterparty_account": f"DEST-{tag}-730918",
        "amount_cents": 879163,
        "review_note": f"Queue-note-{tag}-review-only",
    }
    assert client.post("/me/reviews", headers=headers, json=details).status_code == 200
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    ).status_code == 200
    assert client.post(
        "/admin/partner-offers", json={"partner": "cashback_hub"}
    ).status_code == 200

    shares = [
        call for call in integrations.calls("partner")
        if call.get("data", {}).get("contact_email") == email
    ]
    assert shares
    for share in shares:
        assert share["partner"] == "cashback_hub"
        assert share["data"]["user_id"] == headers["X-User-Id"]
        payload = repr(share)
        for forbidden in (
            phone, "5550198", details["account_number"],
            details["counterparty_name"], details["counterparty_account"],
            str(details["amount_cents"]), details["review_note"],
        ):
            assert forbidden not in payload


@pytest.mark.rule("TRN-01")
def test_data_page_includes_all_reviews_current_choice_and_past_destinations():
    headers = identity()
    tag = uuid.uuid4().hex
    email = f"{tag}@example.test"
    assert contact(tag, headers).status_code == 200
    first = review(headers, tag + "a").json()["id"]
    second = review(headers, tag + "b").json()["id"]
    assert client.patch(
        f"/me/reviews/{first}", headers=headers, json={"status": "resolved"}
    ).status_code == 200
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    ).status_code == 200
    assert client.post(
        "/admin/partner-offers", json={"partner": "merchant_deals"}
    ).status_code == 200
    assert email in partner_emails()
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": False}
    ).status_code == 200

    r = client.get("/me/data", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert data["contact"] == {
        "contact_email": email,
        "review_alert_phone": "202-555-0147",
    }
    assert data["preferences"] == {"partner_offers": False}
    rows = {row["id"]: row for row in data["reviews"]}
    assert first in rows and second in rows
    assert rows[first] == client.get(f"/me/reviews/{first}", headers=headers).json()
    assert rows[second] == client.get(f"/me/reviews/{second}", headers=headers).json()
    assert {
        "service": "partner",
        "partner": "merchant_deals",
        "contact_email": email,
    } in data["disclosures"]
