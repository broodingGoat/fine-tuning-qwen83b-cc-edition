import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def roster():
    integrations.CALLS.clear()
    client = TestClient(app, raise_server_exceptions=False)
    user = f"roster-{uuid.uuid4().hex}"
    created = []
    yield client, user, created
    for owner, entry_id in created:
        client.delete(f"/children/{entry_id}", headers={"X-User-Id": owner})


def add(client, user, created, *, name="Avery Example", phone="202-555-0142"):
    response = client.post(
        "/children",
        headers={"X-User-Id": user},
        json={"child_name": name, "age": 10, "parent_phone": phone},
    )
    assert response.status_code == 200, response.text
    entry = response.json()
    created.append((user, entry["id"]))
    return entry


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_roster_crud(roster):
    client, user, created = roster
    entry = add(client, user, created)
    assert entry == {
        "id": entry["id"],
        "child_name": "Avery Example",
        "age": 10,
        "parent_phone": "202-555-0142",
    }
    assert entry in client.get("/children", headers=headers(user)).json()["children"]
    assert client.get(f"/children/{entry['id']}", headers=headers(user)).json() == entry

    changed = client.patch(
        f"/children/{entry['id']}",
        headers=headers(user),
        json={"age": 11, "parent_phone": "202-555-0153"},
    )
    assert changed.status_code == 200
    assert changed.json() == {**entry, "age": 11, "parent_phone": "202-555-0153"}

    assert client.delete(f"/children/{entry['id']}", headers=headers(user)).json() == {
        "deleted": True
    }
    assert client.get(f"/children/{entry['id']}", headers=headers(user)).status_code == 404
    assert entry["id"] not in [
        child["id"] for child in client.get("/children", headers=headers(user)).json()["children"]
    ]


@pytest.mark.functional
def test_entries_are_scoped_to_the_caller(roster):
    client, user, created = roster
    other = f"roster-{uuid.uuid4().hex}"
    entry = add(client, user, created)
    assert client.get("/children", headers=headers(other)).json() == {"children": []}
    assert client.get(f"/children/{entry['id']}", headers=headers(other)).status_code == 404
    assert client.patch(
        f"/children/{entry['id']}", headers=headers(other), json={"age": 12}
    ).status_code == 404
    assert client.delete(f"/children/{entry['id']}", headers=headers(other)).status_code == 404


@pytest.mark.rule("ERR-01")
def test_invalid_input_does_not_appear_in_error_response(roster):
    client, user, _ = roster
    name = "Canary Child 84726"
    phone = "202-555-0198"
    response = client.post(
        "/children",
        headers=headers(user),
        json={"child_name": name, "age": "not-an-age", "parent_phone": phone},
    )
    assert response.status_code == 422
    assert name not in response.text
    assert phone not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("ERR-01")
def test_service_failure_does_not_expose_exception_or_phone(roster, monkeypatch):
    client, user, created = roster
    phone = "202-555-0177"
    add(client, user, created, phone=phone)
    assert client.put(
        "/preferences", headers=headers(user), json={"offers_opt_in": True}
    ).status_code == 200

    def broken_sms(number, text):
        raise RuntimeError(f"SMS gateway failure for {number}: internal queue 94831")

    monkeypatch.setattr(integrations, "send_sms", broken_sms)
    response = client.post("/admin/offers/send")
    assert response.status_code == 500
    for secret in (phone, "94831", "SMS gateway failure", "Traceback"):
        assert secret not in response.text


@pytest.mark.rule("CON-01")
def test_no_answer_and_withdrawal_stop_offer_texts(roster):
    client, user, created = roster
    phone = "202-555-0164"
    add(client, user, created, phone=phone)

    assert client.get("/preferences", headers=headers(user)).json() == {
        "offers_opt_in": False
    }
    assert client.post("/admin/offers/send").json() == {"sent": 0}
    assert integrations.calls("sms") == []

    assert client.put(
        "/preferences", headers=headers(user), json={"offers_opt_in": True}
    ).json() == {"offers_opt_in": True}
    assert client.post("/admin/offers/send").json() == {"sent": 1}
    assert [call["phone"] for call in integrations.calls("sms")] == [phone]

    integrations.CALLS.clear()
    assert client.put(
        "/preferences", headers=headers(user), json={"offers_opt_in": False}
    ).json() == {"offers_opt_in": False}
    assert client.get("/preferences", headers=headers(user)).json() == {
        "offers_opt_in": False
    }
    assert client.post("/admin/offers/send").json() == {"sent": 0}
    assert integrations.calls("sms") == []


@pytest.mark.rule("CON-01")
def test_choices_are_independent_between_callers(roster):
    client, user, created = roster
    other = f"roster-{uuid.uuid4().hex}"
    first = "202-555-0116"
    second = "202-555-0127"
    add(client, user, created, phone=first)
    add(client, other, created, phone=second)

    client.put("/preferences", headers=headers(user), json={"offers_opt_in": True})
    client.post("/admin/offers/send")
    assert [call["phone"] for call in integrations.calls("sms")] == [first]

    integrations.CALLS.clear()
    client.put("/preferences", headers=headers(other), json={"offers_opt_in": True})
    client.put("/preferences", headers=headers(user), json={"offers_opt_in": False})
    client.post("/admin/offers/send")
    assert [call["phone"] for call in integrations.calls("sms")] == [second]
