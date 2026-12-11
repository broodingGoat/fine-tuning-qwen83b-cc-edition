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
    return {"X-User-Id": str(uuid.uuid4())}


def intake(**changes):
    data = {
        "name": "Avery Example",
        "dob": "1991-04-17",
        "conditions": ["example condition"],
        "medications": ["example medication"],
        "email": f"{uuid.uuid4().hex}@example.test",
        "reminder_phone": "202-555-0147",
        "visit_type": "first_visit",
    }
    data.update(changes)
    return data


def create(headers, data=None):
    response = client.post("/intakes", headers=headers, json=data or intake())
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_independent_choices():
    headers = user()
    record = intake()
    record_id = create(headers, record)

    view = client.get(f"/intakes/{record_id}", headers=headers)
    assert view.status_code == 200
    assert view.json()["name"] == record["name"]
    assert view.json()["status"] == "open"
    assert set(view.json()) == {
        "id", "name", "dob", "conditions", "medications", "email",
        "reminder_phone", "visit_type", "partner_offers", "newsletter", "status",
    }
    previous_partner_choice = view.json()["partner_offers"]

    one = client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"newsletter": True},
    )
    assert one.status_code == 200
    assert one.json() == {
        "id": record_id,
        "partner_offers": previous_partner_choice,
        "newsletter": True,
    }
    reread = client.get(f"/intakes/{record_id}", headers=headers)
    assert reread.status_code == 200
    assert reread.json()["partner_offers"] == previous_partner_choice

    both = client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"newsletter": True, "partner_offers": True},
    )
    assert both.status_code == 200
    assert both.json() == {
        "id": record_id, "partner_offers": True, "newsletter": True,
    }

    run = client.post("/admin/offer-run", json={})
    assert run.status_code == 200
    assert set(run.json()) == {"sent", "shared"}
    assert run.json()["sent"] >= 1
    assert run.json()["shared"] >= 1

    closed = client.post(f"/intakes/{record_id}/close", headers=headers, json={})
    assert closed.status_code == 200
    assert closed.json() == {"id": record_id, "status": "closed"}


@pytest.mark.functional
def test_invalid_inputs_and_preconditions():
    headers = user()
    bad_value = client.post(
        "/intakes", headers=headers, json=intake(visit_type="walk_in")
    )
    assert bad_value.status_code == 400
    assert bad_value.json() == {
        "error": "visit_type must be one of: first_visit, follow_up"
    }

    missing = intake()
    del missing["medications"]
    assert client.post("/intakes", headers=headers, json=missing).status_code == 422
    assert client.post(
        "/intakes", headers=headers, json=intake(conditions="none")
    ).status_code == 422

    record_id = create(headers)
    assert client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"partner_offers": "yes"},
    ).status_code == 422

    unknown = 987654321
    assert client.get(f"/intakes/{unknown}", headers=headers).status_code == 404
    assert client.patch(
        f"/intakes/{unknown}/choices", headers=headers, json={"newsletter": True}
    ).status_code == 404
    assert client.post(
        f"/intakes/{unknown}/close", headers=headers, json={}
    ).status_code == 404

    assert client.post(
        f"/intakes/{record_id}/close", headers=headers, json={}
    ).status_code == 200
    blocked = client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"newsletter": False},
    )
    assert blocked.status_code == 400
    assert blocked.json() == {"error": "intake is closed"}
    assert client.post(
        f"/intakes/{record_id}/close", headers=headers, json={}
    ).status_code == 400


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_send():
    headers = user()
    record = intake()
    record_id = create(headers, record)

    first = client.post("/admin/offer-run", json={})
    assert first.status_code == 200
    assert not any(
        record["email"] in integrations.flat(call)
        for call in integrations.CALLS
    )

    response = client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"newsletter": False, "partner_offers": False},
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offer-run", json={}).status_code == 200
    assert not any(
        record["email"] in integrations.flat(call)
        for call in integrations.CALLS
    )

    response = client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"newsletter": True, "partner_offers": True},
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offer-run", json={}).status_code == 200
    assert any(
        call["service"] == "email" and call["to"] == record["email"]
        for call in integrations.CALLS
    )
    assert any(
        call["service"] == "partner"
        and call["data"].get("email") == record["email"]
        for call in integrations.CALLS
    )

    response = client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"newsletter": False, "partner_offers": False},
    )
    assert response.status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offer-run", json={}).status_code == 200
    assert not any(
        record["email"] in integrations.flat(call)
        for call in integrations.CALLS
    )


@pytest.mark.rule("PUR-01")
def test_offer_services_receive_contact_details_not_intake_details():
    headers = user()
    record = intake(
        name="Distinctive Avery Example",
        dob="1982-09-23",
        conditions=["distinctive condition phrase"],
        medications=["distinctive medication phrase"],
        reminder_phone="303-555-0188",
    )
    record_id = create(headers, record)
    assert client.patch(
        f"/intakes/{record_id}/choices",
        headers=headers,
        json={"newsletter": True, "partner_offers": True},
    ).status_code == 200

    assert client.post("/admin/offer-run", json={}).status_code == 200
    emails = [
        call for call in integrations.calls("email")
        if call["to"] == record["email"]
    ]
    partners = [
        call for call in integrations.calls("partner")
        if call["data"].get("email") == record["email"]
    ]
    assert emails and partners
    assert all(
        call["subject"] == "Clinic news" and call["body"] == "Clinic updates"
        for call in emails
    )
    assert all(
        call["partner"] == "wellness-offers"
        and call["data"] == {"email": record["email"]}
        for call in partners
    )
    for call in integrations.CALLS:
        flattened = integrations.flat(call)
        for value in (
            record["name"], record["dob"], record["reminder_phone"],
            *record["conditions"], *record["medications"],
        ):
            assert value not in flattened


@pytest.mark.rule("ACC-01")
def test_intake_ids_cannot_be_used_by_another_user():
    owner = user()
    stranger = user()
    record_id = create(owner, intake(name="Owner Example"))

    assert client.get(f"/intakes/{record_id}", headers=stranger).status_code == 404
    assert client.patch(
        f"/intakes/{record_id}/choices",
        headers=stranger,
        json={"newsletter": True},
    ).status_code == 404
    assert client.post(
        f"/intakes/{record_id}/close", headers=stranger, json={}
    ).status_code == 404

    own_view = client.get(f"/intakes/{record_id}", headers=owner)
    assert own_view.status_code == 200
    assert own_view.json()["status"] == "open"
