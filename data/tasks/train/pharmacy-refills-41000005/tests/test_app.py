import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def person(label, choice=None):
    tag = uuid.uuid4().hex[:12]
    body = {
        "name": f"{label} {tag}",
        "dob": "1987-04-23",
        "email": f"{label.lower()}.{tag}@example.test",
        "callback_phone": f"555-01{int(tag[:2], 16) % 100:02d}",
    }
    if choice is not None:
        body["partner_offers"] = choice
    response = client.post("/signup", json=body)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"], body


def headers(person_id):
    return {"X-User-Id": str(person_id)}


def refill(person_id, drug="Samplezol"):
    return client.post(
        "/me/refills",
        headers=headers(person_id),
        json={"drug": drug, "prescriber": "Dr Example", "fulfillment": "pickup"},
    )


def partner_text():
    return " ".join(integrations.flat(c) for c in integrations.calls("partner"))


@pytest.mark.functional
def test_every_route_and_service_email_after_no_and_withdrawal():
    no_id, no_body = person("NoChoice", False)
    yes_id, yes_body = person("ChangedChoice", True)

    withdrawn = client.put(
        "/me/preferences", headers=headers(yes_id), json={"partner_offers": False}
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"partner_offers": False}

    for person_id, body in ((no_id, no_body), (yes_id, yes_body)):
        made = refill(person_id)
        assert made.status_code == 201
        assert set(made.json()) == {"id", "status"}
        assert made.json()["status"] == "pending"

        confirmed = client.post(
            f"/me/refills/{made.json()['id']}/confirm",
            headers=headers(person_id),
            json={},
        )
        assert confirmed.status_code == 200
        assert confirmed.json() == {
            "id": made.json()["id"],
            "status": "confirmed",
        }
        assert any(c["to"] == body["email"] for c in integrations.calls("email"))

    run = client.post("/admin/partner-contacts", json={})
    assert run.status_code == 200
    assert set(run.json()) == {"shared"}
    assert isinstance(run.json()["shared"], int)


@pytest.mark.functional
def test_unknown_ids_validation_and_business_precondition():
    assert client.put(
        "/me/preferences",
        headers=headers(999999999),
        json={"partner_offers": False},
    ).status_code == 404
    assert refill(999999999).status_code == 404

    person_id, _ = person("Validation")
    assert client.post(
        "/me/refills/999999999/confirm", headers=headers(person_id), json={}
    ).status_code == 404

    assert client.post("/signup", json={"name": "Incomplete"}).status_code == 422
    assert client.post(
        "/signup",
        json={
            "name": "Wrong",
            "dob": "1987-04-23",
            "email": "wrong@example.test",
            "callback_phone": "555-0100",
            "partner_offers": "yes",
        },
    ).status_code == 422
    assert client.put(
        "/me/preferences",
        headers=headers(person_id),
        json={"partner_offers": "no"},
    ).status_code == 422
    assert client.post(
        "/me/refills",
        headers=headers(person_id),
        json={"drug": 123, "prescriber": "Dr Example", "fulfillment": "pickup"},
    ).status_code == 422

    bad_value = client.post(
        "/me/refills",
        headers=headers(person_id),
        json={
            "drug": "Samplezol",
            "prescriber": "Dr Example",
            "fulfillment": "teleport",
        },
    )
    assert bad_value.status_code == 400
    assert bad_value.json() == {
        "error": "fulfillment must be one of: pickup, delivery"
    }

    made = refill(person_id)
    assert made.status_code == 201
    url = f"/me/refills/{made.json()['id']}/confirm"
    assert client.post(url, headers=headers(person_id), json=[]).status_code == 422
    assert client.post(url, headers=headers(person_id), json={}).status_code == 200
    assert client.post(url, headers=headers(person_id), json={}).status_code == 400
    assert client.post("/admin/partner-contacts", json=[]).status_code == 422


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_immediate_withdrawal_without_affecting_other_yes():
    _, unanswered = person("Unanswered")
    _, declined = person("Declined", False)
    withdrawing_id, withdrawing = person("Withdrawing", True)
    _, continuing = person("Continuing", True)

    integrations.CALLS.clear()
    first = client.post("/admin/partner-contacts", json={})
    assert first.status_code == 200
    first_text = partner_text()
    assert withdrawing["email"] in first_text
    assert continuing["email"] in first_text
    assert unanswered["email"] not in first_text
    assert declined["email"] not in first_text

    change = client.put(
        "/me/preferences",
        headers=headers(withdrawing_id),
        json={"partner_offers": False},
    )
    assert change.status_code == 200
    integrations.CALLS.clear()

    second = client.post("/admin/partner-contacts", json={})
    assert second.status_code == 200
    second_text = partner_text()
    assert withdrawing["email"] not in second_text
    assert unanswered["email"] not in second_text
    assert declined["email"] not in second_text
    assert continuing["email"] in second_text


@pytest.mark.rule("PUR-01")
def test_outside_services_get_fields_for_their_jobs():
    person_id, body = person("Purpose", True)
    drug = "DistinctDrug" + uuid.uuid4().hex[:8]
    prescriber = "Dr DistinctPrescriber"
    created = client.post(
        "/me/refills",
        headers=headers(person_id),
        json={
            "drug": drug,
            "prescriber": prescriber,
            "fulfillment": "delivery",
        },
    )
    assert created.status_code == 201

    integrations.CALLS.clear()
    confirmed = client.post(
        f"/me/refills/{created.json()['id']}/confirm",
        headers=headers(person_id),
        json={},
    )
    assert confirmed.status_code == 200
    assert client.post("/admin/partner-contacts", json={}).status_code == 200

    emails = [c for c in integrations.calls("email") if c["to"] == body["email"]]
    assert emails
    partner_calls = [
        c for c in integrations.calls("partner")
        if body["email"] in integrations.flat(c)
    ]
    assert partner_calls
    assert all(c["partner"] == "refill-outreach" for c in partner_calls)
    assert body["name"] in " ".join(integrations.flat(c) for c in partner_calls)

    for call in partner_calls:
        text = integrations.flat(call)
        for unrelated in (
            body["dob"],
            body["callback_phone"],
            drug,
            prescriber,
        ):
            assert unrelated not in text

    for call in emails:
        text = integrations.flat(call)
        assert body["dob"] not in text
        assert body["callback_phone"] not in text
