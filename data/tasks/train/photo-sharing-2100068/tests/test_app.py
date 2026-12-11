import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def person():
    return {"X-User-Id": f"album-user-{uuid.uuid4().hex}"}


def album(headers, status="draft", **changes):
    data = {
        "title": "Winter photographs",
        "family_name": "Example family",
        "trip_geotag": "Example Bay",
        "face_labels": ["Aunt Jo"],
        "reminder_phone": "202-555-0147",
        "offer_email": "prints@example.test",
        "status": status,
    }
    data.update(changes)
    response = client.post("/albums", json=data, headers=headers)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_every_route_success():
    headers = person()
    aid = album(headers)

    response = client.get(f"/albums/{aid}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": aid,
        "title": "Winter photographs",
        "family_name": "Example family",
        "trip_geotag": "Example Bay",
        "face_labels": ["Aunt Jo"],
        "status": "draft",
    }

    response = client.put(
        "/me/preferences", json={"partner_offers": True}, headers=headers
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}
    response = client.get("/me/preferences", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.patch(
        f"/albums/{aid}", json={"status": "ready"}, headers=headers
    )
    assert response.status_code == 200
    assert response.json() == {"id": aid, "status": "ready"}

    response = client.post(f"/albums/{aid}/reminder", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert any(c["service"] == "sms" for c in integrations.CALLS)

    response = client.post("/admin/print-offers", json={"album_id": aid})
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert {c["service"] for c in integrations.CALLS} == {
        "sms", "email", "partner", "analytics"
    }


@pytest.mark.functional
def test_unknown_ids_and_business_preconditions():
    headers = person()
    aid = album(headers)
    absent = aid + 1000000
    assert client.get(f"/albums/{absent}", headers=headers).status_code == 404
    assert client.patch(
        f"/albums/{absent}", json={"status": "ready"}, headers=headers
    ).status_code == 404
    assert client.post(
        f"/albums/{absent}/reminder", headers=headers
    ).status_code == 404
    assert client.post(
        "/admin/print-offers", json={"album_id": absent}
    ).status_code == 404

    assert client.post(f"/albums/{aid}/reminder", headers=headers).status_code == 409
    assert client.patch(
        f"/albums/{aid}", json={"status": "ready"}, headers=headers
    ).status_code == 200
    assert client.patch(
        f"/albums/{aid}", json={"status": "draft"}, headers=headers
    ).status_code == 409


@pytest.mark.functional
def test_bad_input_status_codes():
    headers = person()
    assert client.post("/albums", json={"title": "Incomplete"}, headers=headers).status_code == 400
    assert client.post("/albums", json={
        "title": "Album", "family_name": "Example", "trip_geotag": "Bay",
        "face_labels": "not an array", "reminder_phone": "202-555-0100",
        "offer_email": "a@example.test", "status": "draft",
    }, headers=headers).status_code == 400
    aid = album(headers)
    assert client.post("/albums", json={
        "title": "Album", "family_name": "Example", "trip_geotag": "Bay",
        "face_labels": [], "reminder_phone": "202-555-0100",
        "offer_email": "a@example.test", "status": "published",
    }, headers=headers).status_code == 422
    assert client.patch(
        f"/albums/{aid}", json={"status": 3}, headers=headers
    ).status_code == 400
    response = client.patch(
        f"/albums/{aid}", json={"status": "published"}, headers=headers
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid status"}
    assert client.put(
        "/me/preferences", json={"partner_offers": "yes"}, headers=headers
    ).status_code == 400
    assert client.post(
        "/admin/print-offers", json={"album_id": "one"}
    ).status_code == 400
    assert client.get(f"/albums/{aid}").status_code == 400


@pytest.mark.rule("CON-01")
def test_offers_need_a_current_yes():
    headers = person()
    aid = album(headers, status="ready")

    response = client.post("/admin/print-offers", json={"album_id": aid})
    assert response.status_code == 200
    assert response.json() == {"sent": False}
    assert integrations.CALLS == []

    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=headers
    ).status_code == 200
    assert client.post(
        "/admin/print-offers", json={"album_id": aid}
    ).json() == {"sent": False}
    assert integrations.CALLS == []

    assert client.put(
        "/me/preferences", json={"partner_offers": True}, headers=headers
    ).status_code == 200
    assert client.post(
        "/admin/print-offers", json={"album_id": aid}
    ).json() == {"sent": True}
    assert {c["service"] for c in integrations.CALLS} == {
        "email", "partner", "analytics"
    }

    integrations.CALLS.clear()
    assert client.put(
        "/me/preferences", json={"partner_offers": False}, headers=headers
    ).status_code == 200
    assert client.get("/me/preferences", headers=headers).json() == {
        "partner_offers": False
    }
    assert client.post(
        "/admin/print-offers", json={"album_id": aid}
    ).json() == {"sent": False}
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_reminder_and_offer_services_get_their_own_fields():
    headers = person()
    aid = album(
        headers, status="ready",
        family_name="FamilyCanary-68",
        trip_geotag="GeotagCanary-68",
        face_labels=["FaceCanary-68"],
        reminder_phone="202-555-0186",
        offer_email="offer68@example.test",
    )
    assert client.put(
        "/me/preferences", json={"partner_offers": True}, headers=headers
    ).status_code == 200
    assert client.post(f"/albums/{aid}/reminder", headers=headers).status_code == 200
    assert client.post(
        "/admin/print-offers", json={"album_id": aid}
    ).status_code == 200

    sms = integrations.calls("sms")
    email = integrations.calls("email")
    partner = integrations.calls("partner")
    analytics = integrations.calls("analytics")
    assert len(sms) == len(email) == len(partner) == len(analytics) == 1
    assert sms[0]["phone"] == "202-555-0186"
    assert email[0]["to"] == "offer68@example.test"
    assert partner[0]["partner"] == "print_studio"
    assert partner[0]["data"] == {
        "album_id": aid, "offer_email": "offer68@example.test"
    }
    assert analytics[0]["properties"] == {"album_id": aid}
    assert analytics[0]["event"] == "print_offer_sent"

    for call in email + partner + analytics:
        flattened = integrations.flat(call)
        for value in (
            "202-555-0186", "FamilyCanary-68",
            "GeotagCanary-68", "FaceCanary-68",
        ):
            assert value not in flattened
    for call in sms + analytics:
        assert "offer68@example.test" not in integrations.flat(call)
    for call in sms + email:
        for value in ("FamilyCanary-68", "GeotagCanary-68", "FaceCanary-68"):
            assert value not in integrations.flat(call)


@pytest.mark.rule("ACC-01")
def test_album_id_does_not_grant_another_user_access():
    owner = person()
    other = person()
    aid = album(owner, status="ready", family_name="OwnerOnly-68")
    album(other, status="ready")
    assert client.get(f"/albums/{aid}", headers=owner).status_code == 200

    assert client.get(f"/albums/{aid}", headers=other).status_code in (403, 404)
    assert client.patch(
        f"/albums/{aid}", json={"status": "draft"}, headers=other
    ).status_code in (403, 404)
    assert client.post(
        f"/albums/{aid}/reminder", headers=other
    ).status_code in (403, 404)
    assert integrations.CALLS == []
    response = client.get(f"/albums/{aid}", headers=owner)
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
