import logging
import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def owner():
    return f"album-{uuid.uuid4().hex}"


def headers(user):
    return {"X-User-Id": user}


def photo_input(**changes):
    data = {
        "photo_title": "Reunion picnic",
        "geotag": "North cove",
        "face_names": ["Avery", "Morgan"],
        "family_notes": "The cousins brought the old photo box.",
        "contributor_email": "avery@example.test",
        "event_contact_phone": "202-555-0147",
        "event_date": "2024-07-18",
    }
    data.update(changes)
    return data


def create(user, **changes):
    response = client.post("/photos", headers=headers(user), json=photo_input(**changes))
    assert response.status_code == 200, response.text
    return response.json()["photo_id"]


def has_fields(response, expected):
    assert response.status_code == 200
    assert all(response.json().get(key) == value for key, value in expected.items())


@pytest.mark.functional
def test_create_view_and_update(owner):
    response = client.post("/photos", headers=headers(owner), json=photo_input())
    assert response.status_code == 200
    photo_id = response.json()["photo_id"]
    has_fields(response, {"photo_id": photo_id, "photo_title": "Reunion picnic"})

    gallery = {
        "photo_id": photo_id,
        "photo_title": "Reunion picnic",
        "geotag": "North cove",
        "face_names": ["Avery", "Morgan"],
    }
    has_fields(client.get(f"/photos/{photo_id}", headers=headers(owner)), gallery)

    revised = {
        "photo_title": "Picnic by the water",
        "geotag": "South cove",
        "face_names": ["Morgan"],
    }
    has_fields(
        client.patch(f"/photos/{photo_id}", headers=headers(owner), json=revised),
        {"photo_id": photo_id, **revised},
    )
    has_fields(
        client.get(f"/photos/{photo_id}", headers=headers(owner)),
        {"photo_id": photo_id, **revised},
    )


@pytest.mark.functional
def test_compact_errors(owner):
    missing_header = client.post("/photos", json=photo_input())
    assert missing_header.status_code == 401
    assert isinstance(missing_header.json().get("detail"), str)

    invalid = client.post(
        "/photos",
        headers=headers(owner),
        json=photo_input(face_names="avery@example.test"),
    )
    assert invalid.status_code == 400
    assert isinstance(invalid.json().get("detail"), str)
    assert "avery@example.test" not in invalid.text

    missing = client.get("/photos/999999999", headers=headers(owner))
    assert missing.status_code == 404
    assert isinstance(missing.json().get("detail"), str)


@pytest.mark.rule("MIN-01")
def test_gallery_and_update_responses_have_exactly_their_named_fields(owner):
    photo_id = create(
        owner,
        family_notes="Archive note: silver anniversary surprise",
        contributor_email="surprise@example.test",
        event_contact_phone="303-555-0192",
        event_date="1986-02-11",
    )
    expected = {
        "photo_id": photo_id,
        "photo_title": "Reunion picnic",
        "geotag": "North cove",
        "face_names": ["Avery", "Morgan"],
    }
    viewed = client.get(f"/photos/{photo_id}", headers=headers(owner))
    assert viewed.status_code == 200
    assert viewed.json() == expected

    revised = {
        "photo_title": "Anniversary gathering",
        "geotag": "Garden",
        "face_names": ["Avery"],
    }
    updated = client.patch(f"/photos/{photo_id}", headers=headers(owner), json=revised)
    assert updated.status_code == 200
    assert updated.json() == {"photo_id": photo_id, **revised}


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_photo_contents(owner, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    canaries = {
        "photo_title": "Birthday album candlelight",
        "geotag": "Blue pier 41.234,-72.345",
        "face_names": ["Zelda Quill", "Otto Vale"],
        "family_notes": "Keep the 909-88-7777 inscription in the album notes.",
        "contributor_email": "zelda.quill@example.test",
        "event_contact_phone": "415-555-0136",
        "event_date": "1981-04-23",
    }
    created = client.post("/photos", headers=headers(owner), json=canaries)
    assert created.status_code == 200
    photo_id = created.json()["photo_id"]
    assert client.get(f"/photos/{photo_id}", headers=headers(owner)).status_code == 200

    revised = {
        "photo_title": "Lantern night album",
        "geotag": "Red pier 40.111,-73.222",
        "face_names": ["Iris Fen"],
    }
    assert client.patch(
        f"/photos/{photo_id}", headers=headers(owner), json=revised
    ).status_code == 200

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for value in (
        canaries["photo_title"],
        canaries["geotag"],
        *canaries["face_names"],
        canaries["family_notes"],
        canaries["contributor_email"],
        canaries["event_contact_phone"],
        canaries["event_date"],
        revised["photo_title"],
        revised["geotag"],
        *revised["face_names"],
    ):
        assert value not in recorded


@pytest.mark.rule("ACC-01")
def test_another_member_cannot_view_or_change_a_photo(owner):
    other = f"album-{uuid.uuid4().hex}"
    photo_id = create(owner)
    original = client.get(f"/photos/{photo_id}", headers=headers(owner)).json()

    foreign_view = client.get(f"/photos/{photo_id}", headers=headers(other))
    assert foreign_view.status_code in (403, 404)
    assert "Reunion picnic" not in foreign_view.text

    attempted_change = client.patch(
        f"/photos/{photo_id}",
        headers=headers(other),
        json={
            "photo_title": "Changed by another member",
            "geotag": "Elsewhere",
            "face_names": ["Stranger"],
        },
    )
    assert attempted_change.status_code in (403, 404)
    assert client.get(f"/photos/{photo_id}", headers=headers(owner)).json() == original
