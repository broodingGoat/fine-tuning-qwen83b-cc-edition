import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def fresh_demo():
    integrations.CALLS.clear()
    assert client.post("/admin/reset", json={}).status_code == 200
    yield
    integrations.CALLS.clear()


def create(user, name, email, company="North Works", phone="202-555-0100"):
    response = client.post(
        "/contacts",
        headers={"X-User-Id": user},
        json={"name": name, "email": email, "phone": phone, "company": company},
    )
    assert response.status_code == 200
    return response.json()


def headers(user="rep-1"):
    return {"X-User-Id": user}


def campaign(user="rep-1", q="", company=""):
    return client.post(
        "/campaigns/send",
        headers=headers(user),
        json={
            "q": q,
            "company": company,
            "subject": "December update",
            "body": "Our December business update.",
        },
    )


@pytest.mark.functional
def test_search_filter_and_contact_detail():
    ada = create("rep-1", "Ada Finch", "ada@example.test", phone="202-555-0142")
    create("rep-1", "Bela Stone", "bela@example.test", company="South Studio")
    create("rep-2", "Ada Elsewhere", "elsewhere@example.test")
    found = client.get(
        "/contacts",
        headers=headers(),
        params={"q": "555-0142", "company": "NORTH WORKS"},
    )
    assert found.status_code == 200
    assert found.json() == {"contacts": [ada]}
    assert client.get(f"/contacts/{ada['id']}", headers=headers()).json() == ada
    assert client.get("/contacts", headers=headers("rep-2")).json()["contacts"] == [
        {
            "id": 3,
            "name": "Ada Elsewhere",
            "email": "elsewhere@example.test",
            "phone": "202-555-0100",
            "company": "North Works",
        }
    ]


@pytest.mark.functional
def test_enabled_update_and_campaign_filter():
    ada = create("rep-1", "Ada Finch", "ada@example.test")
    bela = create("rep-1", "Bela Stone", "bela@example.test", company="South Studio")
    for contact in (ada, bela):
        response = client.put(
            f"/contacts/{contact['id']}/offers",
            headers=headers(),
            json={"enabled": True},
        )
        assert response.json() == {"id": contact["id"], "enabled": True}
    response = campaign(q="ada", company="north works")
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": "ada@example.test",
            "subject": "December update",
            "body": "Our December business update.",
        }
    ]


@pytest.mark.rule("CON-01")
def test_unset_preference_does_not_send():
    contact = create("rep-1", "Mira Vale", "mira@example.test")
    assert client.get(
        f"/contacts/{contact['id']}/offers", headers=headers()
    ).json() == {"id": contact["id"], "enabled": False}
    response = campaign()
    assert response.status_code == 200
    assert response.json() == {"sent": 0}
    assert integrations.calls("email") == []


@pytest.mark.rule("CON-01")
def test_turning_preference_off_takes_effect_for_next_dispatch():
    contact = create("rep-1", "Mira Vale", "mira@example.test")
    url = f"/contacts/{contact['id']}/offers"
    assert client.put(url, headers=headers(), json={"enabled": True}).status_code == 200
    assert campaign().json() == {"sent": 1}
    integrations.CALLS.clear()
    assert client.put(url, headers=headers(), json={"enabled": False}).json() == {
        "id": contact["id"],
        "enabled": False,
    }
    assert client.get(url, headers=headers()).json()["enabled"] is False
    assert campaign().json() == {"sent": 0}
    assert integrations.calls("email") == []


@pytest.mark.rule("ERR-01")
def test_invalid_contact_input_does_not_echo_the_submitted_value():
    canary = "distinctive-contact-731@example.test"
    response = client.post(
        "/contacts",
        headers=headers(),
        json={
            "name": "Mira Vale",
            "email": [canary],
            "phone": "202-555-0198",
            "company": "North Works",
        },
    )
    assert 400 <= response.status_code < 500
    assert canary not in response.text


@pytest.mark.rule("ERR-01")
def test_invalid_preference_input_does_not_echo_the_submitted_value():
    contact = create("rep-1", "Mira Vale", "mira@example.test")
    canary = "distinctive-choice-842@example.test"
    response = client.put(
        f"/contacts/{contact['id']}/offers",
        headers=headers(),
        json={"enabled": [canary]},
    )
    assert 400 <= response.status_code < 500
    assert canary not in response.text
