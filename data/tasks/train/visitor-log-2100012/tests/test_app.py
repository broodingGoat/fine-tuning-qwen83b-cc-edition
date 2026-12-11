import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return "visitor-" + uuid.uuid4().hex


def details(tag=None):
    tag = tag or uuid.uuid4().hex
    return {
        "name": "Visitor " + tag,
        "company": "Example Works " + tag,
        "photo_id_number": "PHOTO-ID-" + tag,
        "offer_email": tag + "@example.test",
        "visit_type": "guest",
    }


def create(user, data=None):
    response = client.post("/visits", headers={"X-User-Id": user}, json=data or details())
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def partner_calls_for(email):
    return [
        call for call in integrations.calls("partner")
        if call["data"].get("offer_email") == email
    ]


@pytest.mark.functional
def test_visit_routes_and_checkout():
    user = identity()
    data = details()
    visit_id = create(user, data)
    headers = {"X-User-Id": user}

    response = client.get(f"/visits/{visit_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": visit_id, **data, "status": "checked_in"
    }

    response = client.put(f"/visits/{visit_id}/checkout", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"id": visit_id, "status": "checked_out"}

    response = client.get(f"/visits/{visit_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "checked_out"

    response = client.put(f"/visits/{visit_id}/checkout", headers=headers, json={})
    assert response.status_code == 400
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_preferences_and_admin_job():
    user = identity()
    data = details()
    create(user, data)
    headers = {"X-User-Id": user}

    response = client.get("/me/preferences", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": None}

    response = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.get("/me/preferences", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.post("/admin/offers/send", json={})
    assert response.status_code == 200
    assert set(response.json()) == {"sent"}
    assert isinstance(response.json()["sent"], int)
    assert partner_calls_for(data["offer_email"])


@pytest.mark.functional
def test_input_and_unknown_id_errors():
    user = identity()
    headers = {"X-User-Id": user}
    assert client.get("/visits/999999999", headers=headers).status_code == 404
    assert client.put(
        "/visits/999999999/checkout", headers=headers, json={}
    ).status_code == 404

    assert client.post(
        "/visits", headers=headers, json={"name": "Incomplete"}
    ).status_code == 422
    bad_type = details()
    bad_type["photo_id_number"] = 123
    assert client.post("/visits", headers=headers, json=bad_type).status_code == 422
    bad_choice = details()
    bad_choice["visit_type"] = "other"
    response = client.post("/visits", headers=headers, json=bad_choice)
    assert response.status_code == 422
    assert response.json() == {"error": "invalid visit_type"}

    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 422
    assert client.put(
        "/me/preferences", headers=headers, json={}
    ).status_code == 422
    assert client.post("/admin/offers/send", json=[]).status_code == 422
    assert client.get("/me/preferences").status_code == 422


@pytest.mark.rule("CON-01")
def test_partner_offers_require_current_yes():
    never_user, no_user, change_user = identity(), identity(), identity()
    never, no, change = details(), details(), details()
    create(never_user, never)
    create(no_user, no)
    create(change_user, change)

    no_headers = {"X-User-Id": no_user}
    change_headers = {"X-User-Id": change_user}
    assert client.put(
        "/me/preferences", headers=no_headers, json={"partner_offers": False}
    ).status_code == 200
    assert client.put(
        "/me/preferences", headers=change_headers, json={"partner_offers": True}
    ).status_code == 200

    response = client.post("/admin/offers/send", json={})
    assert response.status_code == 200
    assert not partner_calls_for(never["offer_email"])
    assert not partner_calls_for(no["offer_email"])
    assert len(partner_calls_for(change["offer_email"])) == 1

    integrations.CALLS.clear()
    assert client.put(
        "/me/preferences", headers=change_headers, json={"partner_offers": False}
    ).status_code == 200
    response = client.post("/admin/offers/send", json={})
    assert response.status_code == 200
    for data in (never, no, change):
        assert not partner_calls_for(data["offer_email"])


@pytest.mark.rule("PUR-01")
def test_partner_receives_offer_fields_not_reception_id():
    user = identity()
    data = details()
    create(user, data)
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    ).status_code == 200

    assert client.post("/admin/offers/send", json={}).status_code == 200
    calls = partner_calls_for(data["offer_email"])
    assert len(calls) == 1
    assert calls[0]["partner"] == "lobby_perks"
    assert calls[0]["data"] == {
        "company": data["company"],
        "offer_email": data["offer_email"],
    }
    assert data["photo_id_number"] not in integrations.flat(calls[0])


@pytest.mark.rule("ACC-01")
def test_another_visitor_cannot_reach_visit_by_id():
    owner, other = identity(), identity()
    data = details()
    visit_id = create(owner, data)
    other_headers = {"X-User-Id": other}

    response = client.get(f"/visits/{visit_id}", headers=other_headers)
    assert response.status_code == 404
    assert data["photo_id_number"] not in response.text

    response = client.put(
        f"/visits/{visit_id}/checkout", headers=other_headers, json={}
    )
    assert response.status_code == 404

    response = client.get(
        f"/visits/{visit_id}", headers={"X-User-Id": owner}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "checked_in"
