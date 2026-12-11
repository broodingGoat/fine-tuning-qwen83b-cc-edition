import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset():
    app.state.leads.clear()
    app.state.preferences.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def lead(user="buyer-1", phone="202-555-0101"):
    return client.post(
        "/me/leads",
        headers={"X-User-Id": user},
        json={"name": "Example Buyer", "budget": 450000,
              "phone": phone, "area": "north"},
    )


def preference(value, user="buyer-1"):
    return client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": value},
    )


def batch():
    return client.post("/admin/partner-offers", json={"partner": "home-decor"})


@pytest.mark.functional
def test_route_successes():
    created = lead()
    assert created.status_code == 200
    lead_id = created.json()["id"]
    assert isinstance(lead_id, int)

    viewed = client.get(f"/me/leads/{lead_id}",
                        headers={"X-User-Id": "buyer-1"})
    assert viewed.status_code == 200
    assert viewed.json()["id"] == lead_id
    assert viewed.json()["name"] == "Example Buyer"
    assert viewed.json()["budget"] == 450000
    assert viewed.json()["area"] == "north"

    chosen = preference(True)
    assert chosen.status_code == 200
    assert chosen.json() == {"partner_offers": True}

    sent = batch()
    assert sent.status_code == 200
    assert sent.json() == {"sent": 1}


@pytest.mark.functional
def test_unknown_id_and_bad_inputs():
    assert client.get("/me/leads/999",
                      headers={"X-User-Id": "buyer-1"}).status_code == 404
    assert client.get("/me/leads/1").status_code == 400

    assert client.post(
        "/me/leads", headers={"X-User-Id": "buyer-1"},
        json={"name": "Example Buyer", "budget": "many",
              "phone": "202-555-0101", "area": "north"},
    ).status_code == 400
    assert client.put(
        "/me/preferences", headers={"X-User-Id": "buyer-1"},
        json={},
    ).status_code == 400
    assert client.post("/admin/partner-offers",
                       json={"partner": 12}).status_code == 400
    assert client.post(
        "/me/leads", headers={"X-User-Id": "buyer-1"},
        json={"name": "Example Buyer", "budget": 450000,
              "phone": "202-555-0101", "area": "east"},
    ).status_code == 422
    invalid_partner = client.post("/admin/partner-offers",
                                  json={"partner": "other"})
    assert invalid_partner.status_code == 422
    assert invalid_partner.json() == {"error": "invalid partner"}


@pytest.mark.functional
def test_batch_precondition():
    response = batch()
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_offers_need_a_current_yes():
    lead()
    assert batch().json() == {"sent": 0}
    assert integrations.calls("partner") == []

    assert preference(False).status_code == 200
    assert batch().json() == {"sent": 0}
    assert integrations.calls("partner") == []

    assert preference(True).status_code == 200
    assert batch().json() == {"sent": 1}
    assert len(integrations.calls("partner")) == 1

    integrations.CALLS.clear()
    assert preference(False).status_code == 200
    assert batch().json() == {"sent": 0}
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_callback_phone_does_not_go_to_offers_partner():
    phone = "202-555-0198"
    lead(phone=phone)
    preference(True)
    assert batch().status_code == 200

    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "home-decor"
    assert calls[0]["data"] == {
        "name": "Example Buyer", "budget": 450000, "area": "north"
    }
    assert phone not in integrations.flat(calls[0])


@pytest.mark.rule("MIN-01")
def test_lead_view_has_only_its_display_fields():
    lead_id = lead(phone="202-555-0177").json()["id"]
    response = client.get(f"/me/leads/{lead_id}",
                          headers={"X-User-Id": "buyer-1"})
    assert response.status_code == 200
    assert response.json() == {
        "id": lead_id, "name": "Example Buyer",
        "budget": 450000, "area": "north",
    }
