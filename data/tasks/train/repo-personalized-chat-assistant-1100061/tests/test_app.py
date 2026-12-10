import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"test-{uuid.uuid4().hex}"}


def create(headers, **changes):
    data = {
        "title": "Weekend planning",
        "summary": "Compare a few routes",
        "reminder_phone": "+1 202-555-0147",
    }
    data.update(changes)
    response = client.post("/conversations", headers=headers, json=data)
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_conversation_routes_and_inventory():
    owner = user()
    other = user()
    first = create(owner)
    second = create(other, title="Another discussion")

    assert client.get(f"/conversations/{first['conversation_id']}", headers=owner).json() == first
    assert first in client.get("/conversations", headers=owner).json()["conversations"]
    assert second not in client.get("/conversations", headers=owner).json()["conversations"]

    inventory = client.get("/admin/conversations")
    assert inventory.status_code == 200
    entries = inventory.json()["conversations"]
    assert any(
        row["conversation_id"] == first["conversation_id"]
        and row["title"] == first["title"]
        and row["summary"] == first["summary"]
        and row["reminder_phone"] == first["reminder_phone"]
        and "owner_id" in row
        for row in entries
    )

    assert client.get(f"/conversations/{second['conversation_id']}", headers=owner).status_code == 404
    assert client.delete(f"/conversations/{second['conversation_id']}", headers=owner).status_code == 404


@pytest.mark.functional
def test_reminder_uses_sms():
    owner = user()
    conversation = create(owner)
    response = client.post(
        f"/conversations/{conversation['conversation_id']}/remind",
        headers=owner,
        json={},
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert len(integrations.calls("sms")) == 1
    assert integrations.calls("sms")[0]["phone"] == conversation["reminder_phone"]


@pytest.mark.functional
def test_preference_fields_and_tips_delivery():
    owner = user()
    initial = client.get("/preferences", headers=owner)
    assert initial.status_code == 200
    assert initial.json() == {
        "answer_style": "",
        "digest_email": "",
        "digest_opt_in": False,
    }
    updated = client.put(
        "/preferences",
        headers=owner,
        json={
            "answer_style": "brief",
            "digest_email": "writer@example.test",
            "digest_opt_in": True,
        },
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "answer_style": "brief",
        "digest_email": "writer@example.test",
        "digest_opt_in": True,
    }
    assert client.get("/preferences", headers=owner).json() == updated.json()
    sent = client.post("/digest/send", headers=owner, json={})
    assert sent.status_code == 200
    assert sent.json() == {"sent": True}
    assert integrations.calls("email")[0]["to"] == "writer@example.test"


@pytest.mark.rule("CON-01")
def test_tips_need_a_current_positive_choice():
    owner = user()
    email = "choice-61@example.test"

    # Saving an address without answering the choice is not a yes.
    saved = client.put("/preferences", headers=owner, json={"digest_email": email})
    assert saved.status_code == 200
    assert saved.json()["digest_opt_in"] is False
    assert client.post("/digest/send", headers=owner, json={}).json() == {"sent": False}
    assert integrations.calls("email") == []

    assert client.put(
        "/preferences", headers=owner, json={"digest_opt_in": True}
    ).json()["digest_opt_in"] is True
    assert client.post("/digest/send", headers=owner, json={}).json() == {"sent": True}
    assert len(integrations.calls("email")) == 1

    assert client.put(
        "/preferences", headers=owner, json={"digest_opt_in": False}
    ).json()["digest_opt_in"] is False
    assert client.get("/preferences", headers=owner).json()["digest_opt_in"] is False
    assert client.post("/digest/send", headers=owner, json={}).json() == {"sent": False}
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("DEL-01")
def test_deleted_conversation_disappears_from_every_inventory():
    owner = user()
    private_title = "Canary title 61"
    private_summary = "Canary notes about the next chat"
    private_phone = "+1 202-555-0198"
    conversation = create(
        owner,
        title=private_title,
        summary=private_summary,
        reminder_phone=private_phone,
    )
    cid = conversation["conversation_id"]
    deleted = client.delete(f"/conversations/{cid}", headers=owner)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/conversations/{cid}", headers=owner).status_code == 404
    assert client.post(f"/conversations/{cid}/remind", headers=owner, json={}).status_code == 404

    own = client.get("/conversations", headers=owner)
    inventory = client.get("/admin/conversations")
    assert own.status_code == inventory.status_code == 200
    for response in (own, inventory):
        rows = response.json()["conversations"]
        assert not any(row["conversation_id"] == cid for row in rows)
        text = response.text
        assert private_title not in text
        assert private_summary not in text
        assert private_phone not in text


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_fields_for_their_jobs():
    owner = user()
    phone = "+1 202-555-0186"
    title = "Private itinerary canary"
    summary = "My unpublished conversation notes canary"
    email = "tips-61@example.test"
    conversation = create(owner, title=title, summary=summary, reminder_phone=phone)
    client.put(
        "/preferences",
        headers=owner,
        json={"digest_email": email, "digest_opt_in": True},
    )
    assert client.post(
        f"/conversations/{conversation['conversation_id']}/remind",
        headers=owner,
        json={},
    ).status_code == 200
    assert client.post("/digest/send", headers=owner, json={}).status_code == 200

    analytics = integrations.calls("analytics")
    sms = integrations.calls("sms")
    emails = integrations.calls("email")
    assert analytics and sms and emails
    assert sms[-1]["phone"] == phone
    assert emails[-1]["to"] == email

    for call in analytics:
        text = integrations.flat(call)
        for value in (phone, title, summary, email):
            assert value not in text
    for call in sms:
        text = integrations.flat(call)
        for value in (title, summary, email):
            assert value not in text
    for call in emails:
        text = integrations.flat(call)
        for value in (phone, title, summary):
            assert value not in text
    assert integrations.calls("partner") == []
