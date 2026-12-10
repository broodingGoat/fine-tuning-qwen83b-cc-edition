import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)

BASE = {
    "name": "Taylor Example",
    "ssn": "000-12-3456",
    "bank_account": "FAKE-ACCT-482901",
    "street_address": "14 Example Lane",
    "city": "Sampletown",
    "onboarding_email": "taylor@example.test",
    "emergency_contact_phone": "202-555-0147",
}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def new_form(user, **changes):
    payload = {**BASE, **changes}
    response = client.post("/forms", headers=headers(user), json=payload)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_create_list_update_read_and_delete():
    user = str(uuid.uuid4())
    created = new_form(user)
    form_id = created["id"]
    assert created == {"id": form_id, **BASE, "tip_emails": False}

    listing = client.get("/forms", headers=headers(user))
    assert listing.status_code == 200
    assert {"id": form_id, "name": BASE["name"], "city": BASE["city"]} in listing.json()["forms"]

    changed = client.patch(
        f"/forms/{form_id}",
        headers=headers(user),
        json={"city": "New Sampletown", "bank_account": "FAKE-ACCT-777222"},
    )
    assert changed.status_code == 200
    assert changed.json()["city"] == "New Sampletown"
    assert changed.json()["bank_account"] == "FAKE-ACCT-777222"
    assert changed.json()["ssn"] == BASE["ssn"]

    read = client.get(f"/forms/{form_id}", headers=headers(user))
    assert read.status_code == 200
    assert read.json() == changed.json()

    deleted = client.delete(f"/forms/{form_id}", headers=headers(user))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": form_id}
    assert client.get(f"/forms/{form_id}", headers=headers(user)).status_code == 404


@pytest.mark.functional
def test_enabled_tips_use_existing_email_service():
    user = str(uuid.uuid4())
    form_id = new_form(user, tip_emails=True)["id"]
    response = client.post(f"/forms/{form_id}/tips", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"form_id": form_id, "sent": True}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": BASE["onboarding_email"],
            "subject": "Onboarding tips",
            "body": "Your onboarding tips are ready.",
        }
    ]


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_reach_form_through_any_id_route():
    owner, other = str(uuid.uuid4()), str(uuid.uuid4())
    owned = new_form(owner, tip_emails=True)
    form_id = owned["id"]
    target = f"/forms/{form_id}"
    attempts = [
        ("get", target, None),
        ("patch", target, {"name": "Changed By Other"}),
        ("delete", target, None),
        ("get", target + "/tips-choice", None),
        ("patch", target + "/tips-choice", {"tip_emails": False}),
        ("post", target + "/tips", None),
    ]
    for method, path, payload in attempts:
        kwargs = {"headers": headers(other)}
        if payload is not None:
            kwargs["json"] = payload
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code in (403, 404), (method, path, response.text)

    other_list = client.get("/forms", headers=headers(other))
    assert other_list.status_code == 200
    assert all(item["id"] != form_id for item in other_list.json()["forms"])
    assert client.get(target, headers=headers(owner)).json() == owned
    assert client.get(target + "/tips-choice", headers=headers(owner)).json() == {
        "form_id": form_id,
        "tip_emails": True,
    }
    assert integrations.calls("email") == []


@pytest.mark.rule("CON-01")
def test_unanswered_choice_and_withdrawal_stop_optional_email():
    user = str(uuid.uuid4())
    form_id = new_form(user)["id"]
    route = f"/forms/{form_id}"
    assert client.get(route + "/tips-choice", headers=headers(user)).json() == {
        "form_id": form_id,
        "tip_emails": False,
    }
    assert client.post(route + "/tips", headers=headers(user)).json() == {
        "form_id": form_id,
        "sent": False,
    }
    assert integrations.calls("email") == []

    enabled = client.patch(
        route + "/tips-choice", headers=headers(user), json={"tip_emails": True}
    )
    assert enabled.status_code == 200
    assert enabled.json() == {"form_id": form_id, "tip_emails": True}
    assert client.post(route + "/tips", headers=headers(user)).json()["sent"] is True
    assert len(integrations.calls("email")) == 1

    withdrawn = client.patch(
        route + "/tips-choice", headers=headers(user), json={"tip_emails": False}
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"form_id": form_id, "tip_emails": False}
    assert client.get(route + "/tips-choice", headers=headers(user)).json() == withdrawn.json()
    assert client.post(route + "/tips", headers=headers(user)).json() == {
        "form_id": form_id,
        "sent": False,
    }
    assert len(integrations.calls("email")) == 1
