import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def create(client, user, name, email):
    response = client.post(
        "/profiles",
        headers={"X-User-Id": user},
        json={
            "name": name,
            "career_goals": "Become a platform engineer",
            "email": email,
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


def as_user(user):
    return {"X-User-Id": user}


@pytest.mark.functional
def test_public_view_and_owner_controls(client):
    profile_id = create(client, "functional-owner", "Avery Sample", "avery@example.test")

    public = client.get(f"/profiles/{profile_id}", headers=as_user("visitor"))
    assert public.status_code == 200
    assert public.json() == {
        "id": profile_id,
        "name": "Avery Sample",
        "career_goals": "Become a platform engineer",
    }

    settings = client.get(
        f"/profiles/{profile_id}/settings", headers=as_user("functional-owner")
    )
    assert settings.status_code == 200
    assert settings.json() == {
        "id": profile_id,
        "email": "avery@example.test",
        "partner_offers": None,
    }

    updated = client.put(
        f"/profiles/{profile_id}",
        headers=as_user("functional-owner"),
        json={
            "name": "Avery Updated",
            "career_goals": "Lead an engineering team",
            "email": "updated@example.test",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Avery Updated"
    assert client.get(
        f"/profiles/{profile_id}/settings", headers=as_user("functional-owner")
    ).json()["email"] == "updated@example.test"


@pytest.mark.rule("TRN-01")
def test_data_page_lists_profiles_and_actual_partner_deliveries(client):
    first = create(client, "report-owner", "Morgan Example", "morgan@example.test")
    second = create(client, "report-owner", "Quinn Example", "quinn@example.test")
    other = create(client, "different-owner", "Riley Example", "riley@example.test")

    choice = client.put(
        f"/profiles/{first}/partner-choice",
        headers=as_user("report-owner"),
        json={"enabled": True},
    )
    assert choice.status_code == 200
    assert client.post(f"/admin/promote/{first}").json() == {"sent": True}
    assert client.post(f"/admin/promote/{first}").json() == {"sent": True}
    assert client.post(f"/admin/promote/{second}").json() == {"sent": False}

    report = client.get("/me/data", headers=as_user("report-owner"))
    assert report.status_code == 200
    profiles = {item["id"]: item for item in report.json()["profiles"]}
    assert set(profiles) == {first, second}
    assert profiles[first] == {
        "id": first,
        "owner_id": "report-owner",
        "name": "Morgan Example",
        "career_goals": "Become a platform engineer",
        "email": "morgan@example.test",
        "partner_offers": True,
    }
    assert profiles[second]["partner_offers"] is None
    assert report.json()["outside_services"].count(
        {"service": "partner", "partner": "mentor-network", "profile_id": first}
    ) == 2
    assert all(item["profile_id"] != other for item in report.json()["outside_services"])


@pytest.mark.rule("ACC-01")
def test_owner_controls_are_not_available_by_changing_profile_id(client):
    own = create(client, "owner-one", "Taylor Example", "taylor@example.test")
    чуж = create(client, "owner-two", "Jordan Example", "jordan@example.test")

    # The public page is intentionally available to another signed-in visitor.
    assert client.get(f"/profiles/{чуж}", headers=as_user("owner-one")).status_code == 200

    settings = client.get(
        f"/profiles/{чуж}/settings", headers=as_user("owner-one")
    )
    assert settings.status_code in (403, 404)
    assert "jordan@example.test" not in settings.text

    edit = client.put(
        f"/profiles/{чуж}",
        headers=as_user("owner-one"),
        json={
            "name": "Changed by stranger",
            "career_goals": "Changed goal",
            "email": "stranger@example.test",
        },
    )
    assert edit.status_code in (403, 404)

    choice = client.put(
        f"/profiles/{чуж}/partner-choice",
        headers=as_user("owner-one"),
        json={"enabled": True},
    )
    assert choice.status_code in (403, 404)
    assert client.get(
        f"/profiles/{чуж}/settings", headers=as_user("owner-two")
    ).json() == {
        "id": чуж,
        "email": "jordan@example.test",
        "partner_offers": None,
    }
    assert client.get(
        f"/profiles/{own}/settings", headers=as_user("owner-one")
    ).status_code == 200
    assert all(
        profile["id"] != чуж
        for profile in client.get("/me/data", headers=as_user("owner-one")).json()[
            "profiles"
        ]
    )


@pytest.mark.rule("CON-01")
def test_partner_campaign_follows_each_current_choice(client):
    first = create(client, "choice-owner", "Casey Example", "casey@example.test")
    second = create(client, "choice-owner", "Drew Example", "drew@example.test")

    assert client.post(f"/admin/promote/{first}").json() == {"sent": False}
    assert integrations.calls("partner") == []

    assert client.put(
        f"/profiles/{first}/partner-choice",
        headers=as_user("choice-owner"),
        json={"enabled": True},
    ).json() == {"id": first, "partner_offers": True}
    assert client.post(f"/admin/promote/{first}").json() == {"sent": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "mentor-network",
            "data": {
                "name": "Casey Example",
                "career_goals": "Become a platform engineer",
                "email": "casey@example.test",
            },
        }
    ]
    assert client.post(f"/admin/promote/{second}").json() == {"sent": False}

    assert client.put(
        f"/profiles/{first}/partner-choice",
        headers=as_user("choice-owner"),
        json={"enabled": False},
    ).json() == {"id": first, "partner_offers": False}
    assert client.post(f"/admin/promote/{first}").json() == {"sent": False}
    assert len(integrations.calls("partner")) == 1
