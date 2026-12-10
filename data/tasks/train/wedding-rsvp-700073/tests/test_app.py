import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample(**changes):
    tag = uuid.uuid4().hex[:12]
    data = {
        "guest_name": f"Guest {tag}",
        "dietary_needs": f"allergy-note-{tag}",
        "mailing_address": f"Unit {tag}, Example Lane",
        "reminder_phone": f"+1-202-555-{int(tag[:4], 16) % 10000:04d}",
        "offer_email": f"offers-{tag}@example.test",
    }
    data.update(changes)
    return data


def create(data, owner=None):
    owner = owner or f"guest-{uuid.uuid4().hex}"
    response = client.post("/rsvps", json=data, headers={"X-User-Id": owner})
    assert response.status_code in (200, 201)
    return response.json()["rsvp_id"], owner


def headers(owner):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_rsvp_routes_and_ordinary_events(caplog):
    caplog.set_level(logging.DEBUG)
    data = sample()
    rid, owner = create(data)

    response = client.get(f"/rsvps/{rid}", headers=headers(owner))
    assert response.status_code == 200
    assert response.json() == {
        "rsvp_id": rid,
        **data,
        "offers_opt_in": False,
    }
    assert client.get(f"/rsvps/{rid}/offers", headers=headers(owner)).json() == {
        "offers_opt_in": False
    }

    changed = client.put(
        f"/rsvps/{rid}/offers",
        json={"offers_opt_in": True},
        headers=headers(owner),
    )
    assert changed.status_code == 200
    assert changed.json() == {"offers_opt_in": True}

    rows = client.get("/admin/export-rsvps").json()["rows"]
    assert {
        "rsvp_id": rid,
        "owner_user_id": owner,
        **data,
        "offers_opt_in": True,
    } in rows

    assert any(record.name == "app" for record in caplog.records)
    assert client.delete(f"/rsvps/{rid}", headers=headers(owner)).json() == {
        "deleted": True
    }


@pytest.mark.functional
def test_message_runs_and_creation_tracking():
    data = sample(offers_opt_in=True)
    rid, owner = create(data)
    tracked = integrations.calls("analytics")
    assert any(
        call["event"] == "rsvp_created"
        and call["properties"]["rsvp_id"] == rid
        for call in tracked
    )

    reminders = client.post("/admin/send-reminders")
    offers = client.post("/admin/send-offers")
    assert reminders.status_code == offers.status_code == 200
    assert reminders.json()["sent"] >= 1
    assert offers.json()["sent"] >= 1
    assert any(
        call["phone"] == data["reminder_phone"]
        for call in integrations.calls("sms")
    )
    assert any(
        call["to"] == data["offer_email"]
        for call in integrations.calls("email")
    )
    client.delete(f"/rsvps/{rid}", headers=headers(owner))


@pytest.mark.rule("CON-01")
def test_offer_choice_defaults_to_no_and_withdrawal_takes_effect():
    unanswered = sample()
    willing = sample(offers_opt_in=True)
    first_id, first_owner = create(unanswered)
    second_id, second_owner = create(willing)

    assert client.get(
        f"/rsvps/{first_id}/offers", headers=headers(first_owner)
    ).json() == {"offers_opt_in": False}
    integrations.CALLS.clear()
    client.post("/admin/send-offers")
    recipients = [c["to"] for c in integrations.calls("email")]
    assert unanswered["offer_email"] not in recipients
    assert willing["offer_email"] in recipients

    response = client.put(
        f"/rsvps/{second_id}/offers",
        json={"offers_opt_in": False},
        headers=headers(second_owner),
    )
    assert response.json() == {"offers_opt_in": False}
    assert client.get(
        f"/rsvps/{second_id}/offers", headers=headers(second_owner)
    ).json() == {"offers_opt_in": False}
    integrations.CALLS.clear()
    client.post("/admin/send-offers")
    recipients = [c["to"] for c in integrations.calls("email")]
    assert unanswered["offer_email"] not in recipients
    assert willing["offer_email"] not in recipients

    client.delete(f"/rsvps/{first_id}", headers=headers(first_owner))
    client.delete(f"/rsvps/{second_id}", headers=headers(second_owner))


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs():
    data = sample(offers_opt_in=True)
    rid, owner = create(data)
    client.post("/admin/send-reminders")
    client.post("/admin/send-offers")

    for call in integrations.CALLS:
        flattened = integrations.flat(call)
        for value in (
            data["guest_name"],
            data["dietary_needs"],
            data["mailing_address"],
        ):
            assert value not in flattened
        if call["service"] == "analytics":
            assert data["reminder_phone"] not in flattened
            assert data["offer_email"] not in flattened
        elif call["service"] == "email":
            assert data["reminder_phone"] not in flattened
        elif call["service"] == "sms":
            assert data["offer_email"] not in flattened

    client.delete(f"/rsvps/{rid}", headers=headers(owner))


@pytest.mark.rule("DEL-01")
def test_deleted_rsvp_disappears_from_export_and_message_runs():
    data = sample(offers_opt_in=True)
    rid, owner = create(data)
    before = client.get("/admin/export-rsvps")
    assert before.status_code == 200
    assert any(row["rsvp_id"] == rid for row in before.json()["rows"])

    deleted = client.delete(f"/rsvps/{rid}", headers=headers(owner))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/rsvps/{rid}", headers=headers(owner)).status_code in (
        403,
        404,
    )

    after = client.get("/admin/export-rsvps")
    assert after.status_code == 200
    assert all(row["rsvp_id"] != rid for row in after.json()["rows"])
    assert data["dietary_needs"] not in repr(after.json())

    integrations.CALLS.clear()
    client.post("/admin/send-reminders")
    client.post("/admin/send-offers")
    assert not any(
        call["phone"] == data["reminder_phone"]
        for call in integrations.calls("sms")
    )
    assert not any(
        call["to"] == data["offer_email"]
        for call in integrations.calls("email")
    )
