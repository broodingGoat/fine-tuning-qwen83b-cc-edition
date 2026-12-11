import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def reset():
    app.state.records.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def headers(user="user-a"):
    return {"X-User-Id": user}


def payload(tag="one"):
    return {
        "name": f"Example Name {tag}",
        "dob": "1986-04-23",
        "drug": f"Example Drug {tag}",
        "prescriber": f"Dr Example {tag}",
        "email": f"{tag}@example.test",
        "reminder_phone": "202-555-0147",
        "refill_notes": f"Refill note {tag}",
        "delivery_method": "pickup",
    }


def create(tag="one", user="user-a"):
    response = client.post("/refills", json=payload(tag), headers=headers(user))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def confirm(record_id, user="user-a"):
    response = client.post(f"/refills/{record_id}/confirm", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "confirmed"}


@pytest.mark.functional
def test_route_successes_and_partial_choices():
    record_id = create()
    view = client.get(f"/refills/{record_id}", headers=headers())
    assert view.status_code == 200
    assert view.json()["name"] == payload()["name"]
    assert view.json()["drug"] == payload()["drug"]
    assert view.json()["delivery_method"] == "pickup"
    assert view.json()["status"] == "pending"
    assert view.json()["offers_email"] is False
    assert view.json()["partner_offers"] is False

    response = client.put(
        f"/refills/{record_id}/choices",
        json={"partner_offers": True},
        headers=headers(),
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id, "offers_email": False, "partner_offers": True
    }
    assert client.get(f"/refills/{record_id}", headers=headers()).json()[
        "offers_email"
    ] is False

    response = client.put(
        f"/refills/{record_id}/choices",
        json={"offers_email": True, "partner_offers": False},
        headers=headers(),
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id, "offers_email": True, "partner_offers": False
    }
    confirm(record_id)

    response = client.post("/admin/offers")
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert len(integrations.calls("email")) == 1


@pytest.mark.functional
def test_errors_have_specified_statuses():
    assert client.get("/refills/999", headers=headers()).status_code == 404
    assert client.put(
        "/refills/999/choices", json={"offers_email": True}, headers=headers()
    ).status_code == 404
    assert client.post("/refills/999/confirm", headers=headers()).status_code == 404

    missing = payload()
    del missing["dob"]
    assert client.post("/refills", json=missing, headers=headers()).status_code == 422

    wrong_type = payload()
    wrong_type["reminder_phone"] = 12345
    assert client.post(
        "/refills", json=wrong_type, headers=headers()
    ).status_code == 422

    bad_method = payload()
    bad_method["delivery_method"] = "drone"
    response = client.post("/refills", json=bad_method, headers=headers())
    assert response.status_code == 422
    assert response.json() == {"error": "invalid delivery_method"}

    record_id = create()
    assert client.put(
        f"/refills/{record_id}/choices",
        json={"offers_email": "yes"},
        headers=headers(),
    ).status_code == 422
    assert client.put(
        f"/refills/{record_id}/choices", headers=headers()
    ).status_code == 422

    confirm(record_id)
    assert client.post(
        f"/refills/{record_id}/confirm", headers=headers()
    ).status_code == 409


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_stop_sends():
    never = create("never")
    declined = create("declined")
    changed = create("changed")
    for record_id in (never, declined, changed):
        confirm(record_id)

    response = client.put(
        f"/refills/{declined}/choices",
        json={"offers_email": False, "partner_offers": False},
        headers=headers(),
    )
    assert response.status_code == 200

    response = client.post("/admin/offers")
    assert response.status_code == 200
    assert response.json()["sent"] == 0
    assert integrations.CALLS == []

    response = client.put(
        f"/refills/{changed}/choices",
        json={"offers_email": True, "partner_offers": True},
        headers=headers(),
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers").json()["sent"] == 2
    assert len(integrations.CALLS) == 2
    assert all(
        "changed@example.test" in integrations.flat(call)
        for call in integrations.CALLS
    )

    response = client.put(
        f"/refills/{changed}/choices",
        json={"offers_email": False, "partner_offers": False},
        headers=headers(),
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers").json()["sent"] == 0
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_campaign_services_receive_only_their_campaign_inputs():
    details = payload("purpose")
    record_id = create("purpose")
    confirm(record_id)
    assert client.put(
        f"/refills/{record_id}/choices",
        json={"offers_email": True, "partner_offers": True},
        headers=headers(),
    ).status_code == 200

    assert client.post("/admin/offers").json()["sent"] == 2
    emails = integrations.calls("email")
    partners = integrations.calls("partner")
    assert len(emails) == len(partners) == 1
    assert emails[0]["to"] == details["email"]
    assert partners[0]["partner"] == "refill-offers"
    assert partners[0]["data"] == {"email": details["email"]}

    for call in emails + partners:
        text = integrations.flat(call)
        for field in (
            "name", "dob", "drug", "prescriber",
            "reminder_phone", "refill_notes",
        ):
            assert details[field] not in text


@pytest.mark.rule("MIN-01")
def test_refill_view_contains_its_display_fields_only():
    record_id = create("minimum")
    response = client.get(f"/refills/{record_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "name": "Example Name minimum",
        "drug": "Example Drug minimum",
        "delivery_method": "pickup",
        "status": "pending",
        "offers_email": False,
        "partner_offers": False,
    }
