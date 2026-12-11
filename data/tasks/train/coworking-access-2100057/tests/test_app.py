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
    return "member-" + uuid.uuid4().hex


def details():
    token = uuid.uuid4().hex[:12]
    return {
        "member_name": "Example Member " + token,
        "badge_id": "BDG-" + token,
        "entry_times": ["2026-12-11T09:15:00Z"],
        "reminder_phone": "+1-202-555-01" + token[:2],
        "offer_email": token + "@example.test",
    }


def create(user, data=None):
    data = data or details()
    response = client.post(
        "/me/profile", headers={"X-User-Id": user}, json=data
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"id": data["badge_id"]}
    return data


@pytest.mark.functional
def test_route_successes_and_deletion():
    user = identity()
    data = create(user)
    headers = {"X-User-Id": user}

    response = client.get("/me/profile", headers=headers)
    assert response.status_code == 200
    assert response.json() == data

    response = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = client.get("/admin/members/" + data["badge_id"])
    assert response.status_code == 200
    assert response.json() == {
        "member_name": data["member_name"],
        "badge_id": data["badge_id"],
        "entry_times": data["entry_times"],
    }

    response = client.post(
        "/admin/offers/send",
        json={"campaign": "Winter desk offers", "channel": "email"},
    )
    assert response.status_code == 200
    assert isinstance(response.json()["sent"], int)
    assert any(
        call["to"] == data["offer_email"]
        for call in integrations.calls("email")
    )

    response = client.post(
        "/admin/offers/send",
        json={"campaign": "Winter desk offers", "channel": "partner"},
    )
    assert response.status_code == 200
    assert isinstance(response.json()["sent"], int)
    assert any(
        call["partner"] == "DeskDeals"
        and call["data"].get("offer_email") == data["offer_email"]
        for call in integrations.calls("partner")
    )

    response = client.delete("/me/profile", headers=headers)
    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.functional
def test_unknown_ids_and_bad_inputs():
    unknown = client.get("/admin/members/BDG-does-not-exist")
    assert unknown.status_code == 404

    user = identity()
    headers = {"X-User-Id": user}
    assert client.get("/me/profile", headers=headers).status_code == 404

    data = details()
    missing = dict(data)
    del missing["reminder_phone"]
    assert client.post(
        "/me/profile", headers=headers, json=missing
    ).status_code == 400

    wrong = dict(data, entry_times="yesterday")
    assert client.post(
        "/me/profile", headers=headers, json=wrong
    ).status_code == 400

    create(user, data)
    assert client.post(
        "/me/profile", headers=headers, json=details()
    ).status_code == 400
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 400
    assert client.post(
        "/admin/offers/send", json={"campaign": 5, "channel": "email"}
    ).status_code == 400

    bad_channel = client.post(
        "/admin/offers/send",
        json={"campaign": "Desk offers", "channel": "carrier pigeon"},
    )
    assert bad_channel.status_code == 422
    assert bad_channel.json() == {"error": "invalid channel"}


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_send():
    unanswered = create(identity())
    no_user = identity()
    declined = create(no_user)
    yes_user = identity()
    withdrawn = create(yes_user)
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": no_user},
        json={"partner_offers": False},
    ).status_code == 200
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": yes_user},
        json={"partner_offers": True},
    ).status_code == 200

    watched = {
        unanswered["offer_email"],
        declined["offer_email"],
        withdrawn["offer_email"],
    }

    def destinations():
        email = {c["to"] for c in integrations.calls("email")}
        partner = {
            c["data"].get("offer_email")
            for c in integrations.calls("partner")
        }
        return email & watched, partner & watched

    for channel in ("email", "partner"):
        integrations.CALLS.clear()
        response = client.post(
            "/admin/offers/send",
            json={"campaign": "December offer", "channel": channel},
        )
        assert response.status_code == 200
        email, partner = destinations()
        expected = {withdrawn["offer_email"]}
        assert (email if channel == "email" else partner) == expected

    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": yes_user},
        json={"partner_offers": False},
    ).status_code == 200
    for channel in ("email", "partner"):
        integrations.CALLS.clear()
        response = client.post(
            "/admin/offers/send",
            json={"campaign": "Next offer", "channel": channel},
        )
        assert response.status_code == 200
        assert destinations() == (set(), set())


@pytest.mark.rule("PUR-01")
def test_offer_services_receive_offer_details_not_access_desk_details():
    user = identity()
    data = create(user)
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    ).status_code == 200

    for channel in ("email", "partner"):
        integrations.CALLS.clear()
        response = client.post(
            "/admin/offers/send",
            json={"campaign": "Meeting room offer", "channel": channel},
        )
        assert response.status_code == 200
        relevant = [
            call for call in integrations.calls(channel)
            if data["offer_email"] in integrations.flat(call)
        ]
        assert relevant
        for call in relevant:
            flat = integrations.flat(call)
            assert data["reminder_phone"] not in flat
            assert data["badge_id"] not in flat
            assert data["member_name"] not in flat
            assert data["entry_times"][0] not in flat


@pytest.mark.rule("DEL-01")
def test_deleted_profile_is_absent_from_directory_and_future_offers():
    user = identity()
    data = create(user)
    assert client.put(
        "/me/preferences",
        headers={"X-User-Id": user},
        json={"partner_offers": True},
    ).status_code == 200

    response = client.delete("/me/profile", headers={"X-User-Id": user})
    assert response.status_code == 204
    assert client.get(
        "/me/profile", headers={"X-User-Id": user}
    ).status_code == 404
    assert client.get(
        "/admin/members/" + data["badge_id"]
    ).status_code == 404

    integrations.CALLS.clear()
    for channel in ("email", "partner"):
        response = client.post(
            "/admin/offers/send",
            json={"campaign": "Later offer", "channel": channel},
        )
        assert response.status_code == 200
    assert all(
        data["offer_email"] not in integrations.flat(call)
        for call in integrations.CALLS
    )
