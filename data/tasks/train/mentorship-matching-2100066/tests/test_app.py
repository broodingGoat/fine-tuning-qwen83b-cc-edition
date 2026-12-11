import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def fresh():
    token = uuid.uuid4().hex
    return token, {"X-User-Id": f"user-{token}"}


def create(headers, token, **changes):
    data = {
        "name": f"Example {token}",
        "career_goals": f"Design leadership {token}",
        "email": f"mentor-{token}@example.test",
        "reminder_phone": f"202-555-{int(token[:4], 16) % 10000:04d}",
        "availability": "open",
    }
    data.update(changes)
    response = client.post("/me/profiles", headers=headers, json=data)
    assert response.status_code == 201
    return response.json()["id"], data


def shares_for(campaign):
    return [
        call for call in integrations.calls("partner")
        if call["data"].get("campaign") == campaign
    ]


@pytest.mark.functional
def test_profile_routes_and_account_deletion():
    token, headers = fresh()
    profile_id, data = create(headers, token)
    expected = {"id": profile_id, **data}

    detail = client.get(f"/me/profiles/{profile_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == expected

    listing = client.get("/me/profiles", headers=headers)
    assert listing.status_code == 200
    assert expected in listing.json()["profiles"]

    deletion = client.delete("/me/account", headers=headers)
    assert deletion.status_code == 204
    assert deletion.content == b""


@pytest.mark.functional
def test_preferences_alert_and_campaign():
    token, headers = fresh()
    profile_id, data = create(headers, token)
    preference = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}

    alert = client.post(
        f"/admin/profiles/{profile_id}/scheduling-alert",
        json={"slot": "Tuesday 14:00"},
    )
    assert alert.status_code == 200
    assert alert.json() == {"queued": True}
    assert any(c["phone"] == data["reminder_phone"] for c in integrations.calls("sms"))

    campaign = f"career-{uuid.uuid4().hex}"
    response = client.post("/admin/partner-offers", json={"campaign": campaign})
    assert response.status_code == 200
    assert isinstance(response.json()["sent"], int)
    assert response.json()["sent"] >= 1
    assert any(
        c["data"]["email"] == data["email"] for c in shares_for(campaign)
    )


@pytest.mark.functional
def test_errors_have_specified_codes():
    token, headers = fresh()
    assert client.post(
        "/me/profiles", headers=headers, json={"name": "Incomplete"}
    ).status_code == 400
    assert client.post(
        "/me/profiles",
        headers=headers,
        json={
            "name": "A", "career_goals": "B", "email": "a@example.test",
            "reminder_phone": "202-555-0100", "availability": "elsewhere",
        },
    ).json() == {"error": "availability must be one of: open, paused"}
    assert client.post(
        "/me/profiles",
        headers=headers,
        json={
            "name": "A", "career_goals": "B", "email": "a@example.test",
            "reminder_phone": 123, "availability": "open",
        },
    ).status_code == 400
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 400
    assert client.put(
        "/me/preferences", headers=headers, json={}
    ).status_code == 400
    assert client.post(
        "/admin/partner-offers", json={"campaign": 123}
    ).status_code == 400
    assert client.post(
        "/admin/profiles/999999999/scheduling-alert", json={"slot": "Monday"}
    ).status_code == 404
    assert client.get(
        "/me/profiles/999999999", headers=headers
    ).status_code == 404
    assert client.get("/me/profiles").status_code == 400

    profile_id, _ = create(headers, token, availability="paused")
    assert client.post(
        f"/admin/profiles/{profile_id}/scheduling-alert", json={}
    ).status_code == 400
    blocked = client.post(
        f"/admin/profiles/{profile_id}/scheduling-alert",
        json={"slot": "Monday"},
    )
    assert blocked.status_code == 409
    assert blocked.json() == {"error": "availability is paused"}


@pytest.mark.rule("CON-01")
def test_partner_offers_require_current_yes():
    token, headers = fresh()
    _, data = create(headers, token)
    campaign = f"initial-{uuid.uuid4().hex}"
    assert client.post(
        "/admin/partner-offers", json={"campaign": campaign}
    ).status_code == 200
    assert not any(c["data"].get("email") == data["email"]
                   for c in shares_for(campaign))

    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": False}
    ).status_code == 200
    campaign = f"declined-{uuid.uuid4().hex}"
    client.post("/admin/partner-offers", json={"campaign": campaign})
    assert not any(c["data"].get("email") == data["email"]
                   for c in shares_for(campaign))

    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    ).status_code == 200
    campaign = f"accepted-{uuid.uuid4().hex}"
    client.post("/admin/partner-offers", json={"campaign": campaign})
    assert any(c["data"].get("email") == data["email"]
               for c in shares_for(campaign))

    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": False}
    ).status_code == 200
    campaign = f"withdrawn-{uuid.uuid4().hex}"
    client.post("/admin/partner-offers", json={"campaign": campaign})
    assert not any(c["data"].get("email") == data["email"]
                   for c in shares_for(campaign))


@pytest.mark.rule("PUR-01")
def test_scheduling_phone_stays_with_scheduling_service():
    token, headers = fresh()
    profile_id, data = create(headers, token)
    client.put("/me/preferences", headers=headers, json={"partner_offers": True})
    alert = client.post(
        f"/admin/profiles/{profile_id}/scheduling-alert",
        json={"slot": "Friday 10:00"},
    )
    assert alert.status_code == 200
    assert any(c["phone"] == data["reminder_phone"] for c in integrations.calls("sms"))

    campaign = f"purpose-{uuid.uuid4().hex}"
    client.post("/admin/partner-offers", json={"campaign": campaign})
    relevant = [
        c for c in shares_for(campaign)
        if c["data"].get("email") == data["email"]
    ]
    assert relevant
    for call in relevant:
        assert call["data"] == {
            "campaign": campaign,
            "name": data["name"],
            "career_goals": data["career_goals"],
            "email": data["email"],
        }
        assert data["reminder_phone"] not in integrations.flat(call)


@pytest.mark.rule("DEL-01")
def test_account_removal_clears_profiles_and_preference():
    token, headers = fresh()
    profile_id, data = create(headers, token)
    client.put("/me/preferences", headers=headers, json={"partner_offers": True})
    result = client.delete("/me/account", headers=headers)
    assert result.status_code == 204
    assert client.get(f"/me/profiles/{profile_id}", headers=headers).status_code == 404

    listing = client.get("/me/profiles", headers=headers)
    assert listing.status_code == 200
    assert not any(p["id"] == profile_id or p["email"] == data["email"]
                   for p in listing.json()["profiles"])

    campaign = f"removed-{uuid.uuid4().hex}"
    client.post("/admin/partner-offers", json={"campaign": campaign})
    assert not any(c["data"].get("email") == data["email"]
                   for c in shares_for(campaign))
    assert client.post(
        f"/admin/profiles/{profile_id}/scheduling-alert",
        json={"slot": "Monday"},
    ).status_code == 404

    _, replacement = create(headers, uuid.uuid4().hex)
    campaign = f"replacement-{uuid.uuid4().hex}"
    client.post("/admin/partner-offers", json={"campaign": campaign})
    assert not any(c["data"].get("email") == replacement["email"]
                   for c in shares_for(campaign))
