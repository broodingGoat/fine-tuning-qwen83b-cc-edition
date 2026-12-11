import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh():
    app.state.profiles.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def create(user="alice", **changes):
    data = {
        "name": "Example Person",
        "age": 28,
        "location": "Exampleton",
        "orientation": "bisexual",
        "email": "example@example.test",
        "reminder_phone": "202-555-0101",
    }
    data.update(changes)
    response = client.post("/profiles", json=data, headers={"X-User-Id": user})
    assert response.status_code == 200
    return response.json()["id"]


def headers(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_routes_and_statuses():
    ident = create()
    response = client.get(f"/profiles/{ident}", headers=headers("alice"))
    assert response.status_code == 200
    assert response.json() == {
        "id": ident, "name": "Example Person", "age": 28,
        "location": "Exampleton", "orientation": "bisexual",
        "email": "example@example.test", "reminder_phone": "202-555-0101",
    }
    response = client.get(f"/profiles/{ident}/preferences", headers=headers("alice"))
    assert response.status_code == 200
    assert set(response.json()) == {"id", "partner_offers"}
    response = client.put(
        f"/profiles/{ident}/preferences",
        json={"partner_offers": True}, headers=headers("alice"),
    )
    assert response.status_code == 200
    assert response.json() == {"id": ident, "partner_offers": True}
    response = client.post("/admin/partner-offers", json={"partner": "local-events"})
    assert response.status_code == 200
    assert response.json() == {"partner": "local-events", "sent": 1}


@pytest.mark.functional
def test_unknown_ids():
    for method, path, body in (
        ("get", "/profiles/999", None),
        ("get", "/profiles/999/preferences", None),
        ("put", "/profiles/999/preferences", {"partner_offers": True}),
    ):
        response = getattr(client, method)(path, headers=headers("alice"), **(
            {"json": body} if body is not None else {}
        ))
        assert response.status_code == 404


@pytest.mark.functional
def test_invalid_inputs_and_precondition():
    assert client.post("/profiles", json={"name": "Incomplete"},
                       headers=headers("alice")).status_code == 400
    assert client.post("/profiles", json={
        "name": "Example", "age": "twenty", "location": "Town",
        "orientation": "queer", "email": "a@example.test",
        "reminder_phone": "202-555-0112",
    }, headers=headers("alice")).status_code == 400
    ident = create(age=19)
    assert client.put(f"/profiles/{ident}/preferences", json={"partner_offers": "yes"},
                      headers=headers("alice")).status_code == 400
    assert client.put(f"/profiles/{ident}/preferences", json={"partner_offers": True},
                      headers=headers("alice")).status_code == 400
    assert client.put(f"/profiles/{ident}/preferences", json={"partner_offers": False},
                      headers=headers("alice")).status_code == 200
    assert client.post("/admin/partner-offers", json={}).status_code == 400
    assert client.post("/admin/partner-offers", json={"partner": 123}).status_code == 400
    response = client.post("/admin/partner-offers", json={"partner": "unknown"})
    assert response.status_code == 400
    assert response.json() == {
        "error": "partner must be one of: local-events, city-dates"
    }


@pytest.mark.rule("CON-01")
def test_answer_required_and_withdrawal_takes_effect_immediately():
    unanswered = create("unanswered", location="Unansweredville")
    declined = create("declined", location="Declinedville")
    approved = create("approved", location="Approvedville")
    for user, ident, choice in (
        ("declined", declined, False), ("approved", approved, True)
    ):
        assert client.put(f"/profiles/{ident}/preferences",
                          json={"partner_offers": choice},
                          headers=headers(user)).status_code == 200

    def send():
        integrations.CALLS.clear()
        r = client.post("/admin/partner-offers", json={"partner": "city-dates"})
        assert r.status_code == 200
        return {c["data"].get("location") for c in integrations.calls("partner")}

    assert send() == {"Approvedville"}
    assert client.put(f"/profiles/{approved}/preferences",
                      json={"partner_offers": False},
                      headers=headers("approved")).status_code == 200
    assert send() == set()
    assert client.get(f"/profiles/{unanswered}/preferences",
                      headers=headers("unanswered")).status_code == 200


@pytest.mark.rule("PUR-01")
def test_partner_receives_offer_details_not_contact_or_display_details():
    ident = create(
        name="Distinct Display Name", age=34, location="Offerborough",
        orientation="queer", email="distinct@example.test",
        reminder_phone="202-555-0198",
    )
    assert client.put(f"/profiles/{ident}/preferences",
                      json={"partner_offers": True},
                      headers=headers("alice")).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/partner-offers",
                       json={"partner": "local-events"}).status_code == 200
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0] == {
        "service": "partner", "partner": "local-events",
        "data": {"age": 34, "location": "Offerborough", "orientation": "queer"},
    }
    for call in integrations.CALLS:
        text = integrations.flat(call)
        assert "distinct@example.test" not in text
        assert "202-555-0198" not in text
        assert "Distinct Display Name" not in text


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_or_change_profile_or_preferences():
    ident = create("owner", location="Ownerstown")
    for path in (f"/profiles/{ident}", f"/profiles/{ident}/preferences"):
        response = client.get(path, headers=headers("stranger"))
        assert response.status_code in (403, 404)
        assert "Ownerstown" not in response.text
    response = client.put(
        f"/profiles/{ident}/preferences", json={"partner_offers": True},
        headers=headers("stranger"),
    )
    assert response.status_code in (403, 404)
    own = client.get(f"/profiles/{ident}/preferences", headers=headers("owner"))
    assert own.status_code == 200
    assert own.json()["partner_offers"] is False
