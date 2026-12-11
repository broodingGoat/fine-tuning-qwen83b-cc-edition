import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clean():
    app.state.registry.clear()
    app.state.preferences.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def header(who):
    return {"X-User-Id": who}


def create(client, who="one", **changes):
    data = {
        "household_size": 3,
        "monthly_income": 1100,
        "street_address": "28 Example Lane",
        "city": "Sampleton",
        "offer_email": "offers28@example.test",
        "delivery_phone": "202-555-0128",
    }
    data.update(changes)
    response = client.post("/me/households", json=data, headers=header(who))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes(client):
    ident = create(client)
    view = client.get(f"/me/households/{ident}", headers=header("one"))
    assert view.status_code == 200
    assert view.json() == {
        "id": ident, "household_size": 3, "city": "Sampleton", "status": "active"
    }

    contact = client.put(
        f"/me/households/{ident}/contact",
        json={"delivery_phone": "202-555-0130"},
        headers=header("one"),
    )
    assert contact.status_code == 200
    assert contact.json() == {"id": ident, "delivery_phone": "202-555-0130"}

    preference = client.put(
        "/me/preferences", json={"partner_offers": True}, headers=header("one")
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    job = client.post("/admin/partner-offers", json={"partner": "harvest"})
    assert job.status_code == 200
    assert job.json() == {"sent": 1}

    close = client.post(f"/me/households/{ident}/close", json={}, headers=header("one"))
    assert close.status_code == 200
    assert close.json() == {"id": ident, "status": "closed"}


@pytest.mark.functional
def test_errors(client):
    assert client.get("/me/households/999", headers=header("one")).status_code == 404
    assert client.put(
        "/me/households/999/contact",
        json={"delivery_phone": "202-555-0199"},
        headers=header("one"),
    ).status_code == 404
    assert client.post(
        "/me/households/999/close", json={}, headers=header("one")
    ).status_code == 404

    assert client.post(
        "/me/households", json={"household_size": 2}, headers=header("one")
    ).status_code == 422
    assert client.post(
        "/me/households",
        json={
            "household_size": "two",
            "monthly_income": 100,
            "street_address": "1 Example St",
            "city": "Sampleton",
            "offer_email": "a@example.test",
            "delivery_phone": "202-555-0101",
        },
        headers=header("one"),
    ).status_code == 422
    assert client.put(
        "/me/preferences", json={"partner_offers": "yes"}, headers=header("one")
    ).status_code == 422
    assert client.post(
        "/admin/partner-offers", json={"partner": "other"}
    ).status_code == 422
    assert client.post(
        "/admin/partner-offers", json={"partner": 28}
    ).status_code == 422
    assert client.get("/me/households/1").status_code == 422

    ident = create(client)
    assert client.put(
        f"/me/households/{ident}/contact", json={}, headers=header("one")
    ).status_code == 422
    assert client.put(
        f"/me/households/{ident}/contact",
        json={"delivery_phone": 28},
        headers=header("one"),
    ).status_code == 422
    assert client.post(
        f"/me/households/{ident}/close", json={}, headers=header("one")
    ).status_code == 200
    assert client.put(
        f"/me/households/{ident}/contact",
        json={"delivery_phone": "202-555-0155"},
        headers=header("one"),
    ).status_code == 400
    assert client.post(
        f"/me/households/{ident}/close", json={}, headers=header("one")
    ).status_code == 400


@pytest.mark.rule("CON-01")
def test_partner_offer_choice_and_withdrawal(client):
    create(client, "unanswered", offer_email="unanswered28@example.test")
    create(client, "declined", offer_email="declined28@example.test")
    create(client, "accepted", offer_email="accepted28@example.test")
    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=header("declined")
    ).status_code == 200
    assert client.put(
        "/me/preferences", json={"partner_offers": True}, headers=header("accepted")
    ).status_code == 200

    first = client.post("/admin/partner-offers", json={"partner": "harvest"})
    assert first.status_code == 200
    assert first.json()["sent"] == 1
    assert len(integrations.calls("partner")) == 1
    assert "accepted28@example.test" in integrations.flat(
        integrations.calls("partner")[0]
    )

    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=header("accepted")
    ).status_code == 200
    integrations.CALLS.clear()
    second = client.post("/admin/partner-offers", json={"partner": "harvest"})
    assert second.status_code == 200
    assert second.json()["sent"] == 0
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_delivery_details_do_not_go_to_partner(client):
    phone = "202-555-0187"
    address = "87 Particular Example Road"
    create(
        client,
        "purpose",
        delivery_phone=phone,
        street_address=address,
        monthly_income=1873,
    )
    client.put(
        "/me/preferences", json={"partner_offers": True}, headers=header("purpose")
    )
    result = client.post("/admin/partner-offers", json={"partner": "pantry"})
    assert result.status_code == 200
    assert result.json()["sent"] == 1
    assert len(integrations.CALLS) == 1
    call = integrations.calls("partner")[0]
    assert call["partner"] == "pantry"
    assert call["data"]["offer_email"] == "offers28@example.test"
    assert call["data"]["city"] == "Sampleton"
    contents = integrations.flat(call)
    assert phone not in contents
    assert address not in contents
    assert "1873" not in contents


@pytest.mark.rule("ACC-01")
def test_household_id_paths_are_owned(client):
    own = create(client, "alice", delivery_phone="202-555-0111")
    other = create(
        client,
        "bob",
        offer_email="bob28@example.test",
        delivery_phone="202-555-0122",
    )
    assert client.get(
        f"/me/households/{own}", headers=header("alice")
    ).status_code == 200
    assert client.get(
        f"/me/households/{other}", headers=header("alice")
    ).status_code == 404
    assert client.put(
        f"/me/households/{other}/contact",
        json={"delivery_phone": "202-555-0199"},
        headers=header("alice"),
    ).status_code == 404
    assert client.post(
        f"/me/households/{other}/close", json={}, headers=header("alice")
    ).status_code == 404
    assert client.get(
        f"/me/households/{other}", headers=header("bob")
    ).json()["status"] == "active"
    assert app.state.registry[other]["delivery_phone"] == "202-555-0122"
