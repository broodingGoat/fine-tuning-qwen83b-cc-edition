import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean():
    app.state.members.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def member(user="u1", **changes):
    data = {
        "user_id": user,
        "name": "Avery Example",
        "family_members": ["Jordan Example", "Casey Example"],
        "religion": "Example Congregation",
        "offer_email": "avery@example.test",
        "gathering_reminder_phone": "202-555-0147",
        "directory_visibility": "listed",
    }
    data.update(changes)
    response = client.post("/admin/members", json=data)
    assert response.status_code == 200
    return response.json()["id"]


def headers(user="u1"):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_routes_success():
    ident = member()
    card = client.get("/me/card", headers=headers())
    assert card.status_code == 200
    assert all(card.json()[key] == value for key, value in {
        "id": ident, "name": "Avery Example", "religion": "Example Congregation"
    }.items())

    preference = client.put(
        "/me/preferences", headers=headers(), json={"partner_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    sent = client.post("/admin/offers", json={"partner": "neighborhood_market"})
    assert sent.status_code == 200
    assert sent.json() == {"sent": 1}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_errors_and_precondition():
    empty = client.post("/admin/offers", json={"partner": "neighborhood_market"})
    assert empty.status_code == 400
    assert empty.json() == {"error": "no members"}

    assert client.get("/me/card", headers=headers("absent")).status_code == 404
    assert client.put(
        "/me/preferences", headers=headers("absent"), json={"partner_offers": True}
    ).status_code == 404
    assert client.get("/me/card").status_code == 422

    invalid = {
        "user_id": "u1", "name": "Avery Example",
        "family_members": [], "religion": "Example Congregation",
        "offer_email": "avery@example.test",
        "gathering_reminder_phone": "202-555-0147",
        "directory_visibility": "elsewhere",
    }
    response = client.post("/admin/members", json=invalid)
    assert response.status_code == 422
    assert response.json() == {"error": "invalid directory_visibility"}

    invalid["directory_visibility"] = "listed"
    invalid["family_members"] = "not an array"
    assert client.post("/admin/members", json=invalid).status_code == 422

    member()
    assert client.put(
        "/me/preferences", headers=headers(), json={"partner_offers": "yes"}
    ).status_code == 422
    assert client.post("/admin/offers", json={"partner": 12}).status_code == 422


@pytest.mark.rule("CON-01")
def test_partner_offers_need_current_yes():
    member("unanswered", offer_email="unanswered@example.test")
    member("declined", offer_email="declined@example.test")
    member("changed", offer_email="changed@example.test")
    member("accepted", offer_email="accepted@example.test")

    for user, choice in [("declined", False), ("changed", True), ("accepted", True)]:
        assert client.put(
            "/me/preferences", headers=headers(user),
            json={"partner_offers": choice},
        ).status_code == 200

    assert client.put(
        "/me/preferences", headers=headers("changed"),
        json={"partner_offers": False},
    ).status_code == 200
    response = client.post("/admin/offers", json={"partner": "neighborhood_market"})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    text = repr(calls)
    assert "accepted@example.test" in text
    for email in (
        "unanswered@example.test", "declined@example.test",
        "changed@example.test",
    ):
        assert email not in text


@pytest.mark.rule("PUR-01")
def test_reminder_and_directory_details_do_not_go_to_offer_partner():
    member(
        name="Avery Example",
        family_members=["FamilyCanary Example"],
        religion="ReligionCanary Congregation",
        gathering_reminder_phone="202-555-0189",
    )
    client.put(
        "/me/preferences", headers=headers(), json={"partner_offers": True}
    )
    assert client.post(
        "/admin/offers", json={"partner": "neighborhood_market"}
    ).status_code == 200

    calls = integrations.CALLS
    assert len(calls) == 1
    assert calls[0]["service"] == "partner"
    assert calls[0]["data"]["name"] == "Avery Example"
    assert calls[0]["data"]["offer_email"] == "avery@example.test"
    contents = repr(calls)
    for value in ("202-555-0189", "FamilyCanary", "ReligionCanary"):
        assert value not in contents


@pytest.mark.rule("MIN-01")
def test_card_contains_just_its_display_fields():
    ident = member()
    response = client.get("/me/card", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": ident,
        "name": "Avery Example",
        "religion": "Example Congregation",
    }
