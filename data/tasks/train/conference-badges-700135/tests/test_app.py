import logging

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_badges():
    app.state.badges.clear()
    app.state.next_id = 1
    yield
    app.state.badges.clear()


def attendee(user):
    return {"X-User-Id": user}


def make_badge(user="attendee-a", **changes):
    data = {
        "name": "Alex Example",
        "company": "Example Conference Co",
        "dietary_needs": "Vegetarian",
        "badge_contact_email": "alex@example.test",
        "pickup_phone": "202-555-0142",
    }
    data.update(changes)
    response = client.post("/badges", headers=attendee(user), json=data)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_create_view_edit_preview_and_list():
    badge = make_badge()
    assert set(badge) == {
        "id", "name", "company", "dietary_needs",
        "badge_contact_email", "pickup_phone",
    }
    badge_id = badge["id"]

    viewed = client.get(f"/badges/{badge_id}", headers=attendee("attendee-a"))
    assert viewed.status_code == 200
    assert viewed.json() == badge

    preview = client.get(
        f"/badges/{badge_id}/preview", headers=attendee("attendee-a")
    )
    assert preview.status_code == 200
    assert preview.json() == {
        "id": badge_id, "name": "Alex Example", "company": "Example Conference Co"
    }

    changed = client.patch(
        f"/badges/{badge_id}",
        headers=attendee("attendee-a"),
        json={"company": "New Booth Co", "dietary_needs": "No peanuts"},
    )
    assert changed.status_code == 200
    assert changed.json() == {**badge, "company": "New Booth Co",
                              "dietary_needs": "No peanuts"}
    listing = client.get("/badges", headers=attendee("attendee-a"))
    assert listing.status_code == 200
    assert listing.json() == {"badges": [changed.json()]}


@pytest.mark.functional
def test_bulk_export_has_every_current_badge():
    first = make_badge("attendee-a")
    second = make_badge(
        "attendee-b", name="Blair Example", company="Other Booth Co"
    )
    response = client.get("/admin/export")
    assert response.status_code == 200
    assert response.json() == {
        "badges": [
            {key: badge[key] for key in ("id", "name", "company", "dietary_needs")}
            for badge in (first, second)
        ]
    }


@pytest.mark.rule("LOG-01")
def test_badge_values_never_appear_in_event_output(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="app")
    values = (
        "Zelda Canaryname",
        "Quasar Canarybooth",
        "Sesame allergy Canaryphrase",
        "zelda.canary@example.test",
        "202-555-0198",
        "Orion Changedbooth",
    )
    badge = make_badge(
        name=values[0],
        company=values[1],
        dietary_needs=values[2],
        badge_contact_email=values[3],
        pickup_phone=values[4],
    )
    badge_id = badge["id"]
    assert client.get(
        f"/badges/{badge_id}", headers=attendee("attendee-a")
    ).status_code == 200
    assert client.get(
        f"/badges/{badge_id}/preview", headers=attendee("attendee-a")
    ).status_code == 200
    assert client.patch(
        f"/badges/{badge_id}", headers=attendee("attendee-a"),
        json={"company": values[5]},
    ).status_code == 200
    assert client.get("/badges", headers=attendee("attendee-a")).status_code == 200
    assert client.get("/admin/export").status_code == 200
    assert client.delete(
        f"/badges/{badge_id}", headers=attendee("attendee-a")
    ).status_code == 200

    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    for value in values:
        assert value not in output


@pytest.mark.rule("DEL-01")
def test_deleted_badge_disappears_from_all_views_and_bulk_export():
    removed = make_badge(
        "attendee-a", name="Deleted Example",
        dietary_needs="No sesame"
    )
    retained = make_badge(
        "attendee-b", name="Retained Example",
        dietary_needs="No dairy"
    )
    badge_id = removed["id"]
    response = client.delete(
        f"/badges/{badge_id}", headers=attendee("attendee-a")
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    assert client.get(
        f"/badges/{badge_id}", headers=attendee("attendee-a")
    ).status_code == 404
    assert client.get(
        f"/badges/{badge_id}/preview", headers=attendee("attendee-a")
    ).status_code == 404
    assert client.get(
        "/badges", headers=attendee("attendee-a")
    ).json() == {"badges": []}

    exported = client.get("/admin/export")
    assert exported.status_code == 200
    assert exported.json() == {
        "badges": [
            {key: retained[key]
             for key in ("id", "name", "company", "dietary_needs")}
        ]
    }


@pytest.mark.rule("ACC-01")
def test_another_attendee_cannot_use_any_badge_id_route():
    own = make_badge("attendee-a", name="Alex Example")
    other = make_badge("attendee-b", name="Blair Example")
    other_id = other["id"]

    assert client.get(
        "/badges", headers=attendee("attendee-a")
    ).json() == {"badges": [own]}

    assert client.get(
        f"/badges/{other_id}", headers=attendee("attendee-a")
    ).status_code in (403, 404)
    assert client.get(
        f"/badges/{other_id}/preview", headers=attendee("attendee-a")
    ).status_code in (403, 404)
    assert client.patch(
        f"/badges/{other_id}", headers=attendee("attendee-a"),
        json={"dietary_needs": "Changed by someone else"},
    ).status_code in (403, 404)
    assert client.delete(
        f"/badges/{other_id}", headers=attendee("attendee-a")
    ).status_code in (403, 404)

    response = client.get(
        f"/badges/{other_id}", headers=attendee("attendee-b")
    )
    assert response.status_code == 200
    assert response.json() == other
