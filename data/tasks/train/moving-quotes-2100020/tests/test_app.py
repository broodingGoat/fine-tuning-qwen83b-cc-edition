import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


pytestmark = []


@pytest.fixture(autouse=True)
def reset_state():
    app.state.quotes.clear()
    app.state.preferences.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def quote(**changes):
    data = {
        "name": "Morgan Example",
        "old_address": "12 Sample Street",
        "new_address": "34 Demo Avenue",
        "new_city": "Testville",
        "phone": "202-555-0142",
        "move_size": "studio",
    }
    data.update(changes)
    return data


def create(client, user="morgan", **changes):
    response = client.post("/quotes", json=quote(**changes), headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes(client):
    user = headers("morgan")
    assert client.get("/me/preferences", headers=user).status_code == 200

    preference = client.put(
        "/me/preferences", json={"partner_offers": True}, headers=user
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}
    assert client.get("/me/preferences", headers=user).json() == {
        "partner_offers": True
    }

    qid = create(client)
    viewed = client.get(f"/quotes/{qid}", headers=user)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": qid,
        "name": "Morgan Example",
        "old_address": "12 Sample Street",
        "new_address": "34 Demo Avenue",
        "new_city": "Testville",
        "move_size": "studio",
        "status": "draft",
    }

    changed = client.put(
        f"/quotes/{qid}/destination",
        json={"new_address": "56 Fixture Road", "new_city": "Newtown"},
        headers=user,
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": qid,
        "new_address": "56 Fixture Road",
        "new_city": "Newtown",
    }

    finalized = client.post(f"/quotes/{qid}/finalize", json={}, headers=user)
    assert finalized.status_code == 200
    assert finalized.json() == {"id": qid, "status": "finalized"}

    dispatched = client.post("/admin/dispatch-offers", json={})
    assert dispatched.status_code == 200
    assert dispatched.json() == {"sent": 1}


@pytest.mark.functional
def test_bad_inputs_unknown_ids_and_preconditions(client):
    user = headers("morgan")
    for method, path, body in [
        ("get", "/quotes/9999", None),
        ("put", "/quotes/9999/destination", {"new_address": "A", "new_city": "B"}),
        ("post", "/quotes/9999/finalize", {}),
    ]:
        response = getattr(client, method)(path, headers=user, **(
            {} if body is None else {"json": body}
        ))
        assert response.status_code == 404

    assert client.post("/quotes", json={"name": "Missing"}, headers=user).status_code == 400
    assert client.post(
        "/quotes", json=quote(phone=123), headers=user
    ).status_code == 400
    invalid = client.post(
        "/quotes", json=quote(move_size="palace"), headers=user
    )
    assert invalid.status_code == 400
    assert invalid.json() == {
        "error": "move_size must be one of: studio, one_bedroom, two_bedroom"
    }
    assert client.put(
        "/me/preferences", json={"partner_offers": "yes"}, headers=user
    ).status_code == 400
    assert client.put(
        "/me/preferences", json={}, headers=user
    ).status_code == 400

    qid = create(client)
    assert client.put(
        f"/quotes/{qid}/destination",
        json={"new_address": 42, "new_city": "B"},
        headers=user,
    ).status_code == 400
    assert client.post(f"/quotes/{qid}/finalize", json={}, headers=user).status_code == 200
    blocked = client.put(
        f"/quotes/{qid}/destination",
        json={"new_address": "Another Road", "new_city": "Elsewhere"},
        headers=user,
    )
    assert blocked.status_code == 400
    assert blocked.json() == {"error": "quote is finalized"}
    assert client.post(
        f"/quotes/{qid}/finalize", json={}, headers=user
    ).status_code == 400


@pytest.mark.rule("CON-01")
def test_offer_preference_requires_yes_and_withdrawal_is_immediate(client):
    create(client, "unanswered", new_city="Unset City")
    create(client, "declined", new_city="No City")
    create(client, "agreed", new_city="Yes City")
    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=headers("declined")
    ).status_code == 200
    assert client.put(
        "/me/preferences", json={"partner_offers": True}, headers=headers("agreed")
    ).status_code == 200

    first = client.post("/admin/dispatch-offers", json={})
    assert first.status_code == 200
    assert first.json() == {"sent": 1}
    assert [call["data"]["new_city"] for call in integrations.calls("partner")] == [
        "Yes City"
    ]

    integrations.CALLS.clear()
    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=headers("agreed")
    ).status_code == 200
    second = client.post("/admin/dispatch-offers", json={})
    assert second.status_code == 200
    assert second.json() == {"sent": 0}
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_partner_receives_offer_fields_not_callback_details(client):
    qid = create(
        client,
        name="Distinct Name",
        old_address="Old Origin 91",
        new_address="Destination Building 82",
        new_city="Welcome City",
        phone="202-555-0199",
    )
    client.put(
        "/me/preferences", json={"partner_offers": True}, headers=headers("morgan")
    )
    response = client.post("/admin/dispatch-offers", json={})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert integrations.CALLS == [
        {
            "service": "partner",
            "partner": "welcome_offers",
            "data": {"quote_id": qid, "new_city": "Welcome City"},
        }
    ]


@pytest.mark.rule("ACC-01")
def test_quote_ids_cannot_be_used_by_another_caller(client):
    qid = create(client, "owner")
    outsider = headers("outsider")
    original = client.get(f"/quotes/{qid}", headers=headers("owner")).json()

    assert client.get(f"/quotes/{qid}", headers=outsider).status_code == 404
    assert client.put(
        f"/quotes/{qid}/destination",
        json={"new_address": "Intruder Road", "new_city": "Intruder City"},
        headers=outsider,
    ).status_code == 404
    assert client.post(
        f"/quotes/{qid}/finalize", json={}, headers=outsider
    ).status_code == 404
    assert client.get(f"/quotes/{qid}", headers=headers("owner")).json() == original

    own_id = create(client, "outsider")
    assert client.get(f"/quotes/{own_id}", headers=outsider).status_code == 200
    assert client.get(f"/quotes/{own_id}", headers=headers("owner")).status_code == 404
