import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": "album-" + uuid.uuid4().hex}


def photo(**changes):
    data = {
        "title": "Sunday picnic",
        "geotag": "Riverside park",
        "face_names": ["Ari", "Bea"],
        "captured_on": "2026-06-14",
        "notification_email": "album@example.test",
        "visibility": "family",
    }
    data.update(changes)
    return data


def create(headers, **changes):
    response = client.post("/photos", headers=headers, json=photo(**changes))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_every_route_success():
    headers = user()
    ident = create(headers, visibility="album_only")
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("analytics")) == 1

    response = client.get(f"/photos/{ident}", headers=headers)
    assert response.status_code == 200
    assert {
        "id": ident,
        "title": "Sunday picnic",
        "geotag": "Riverside park",
        "face_names": ["Ari", "Bea"],
        "visibility": "album_only",
        "state": "draft",
    }.items() <= response.json().items()

    response = client.patch(
        f"/photos/{ident}", headers=headers,
        json={"title": "New title", "geotag": "Garden", "face_names": ["Cam"]},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "New title"
    assert response.json()["geotag"] == "Garden"
    assert response.json()["face_names"] == ["Cam"]
    assert response.json()["state"] == "draft"

    response = client.post(f"/photos/{ident}/publish", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"id": ident, "state": "published"}
    assert client.get(f"/photos/{ident}", headers=headers).json()["state"] == "published"


@pytest.mark.functional
def test_unknown_id_and_owner_boundary():
    headers = user()
    ident = create(headers)
    missing = ident + 1000000
    assert client.get(f"/photos/{missing}", headers=headers).status_code == 404
    assert client.patch(
        f"/photos/{missing}", headers=headers,
        json={"title": "X", "geotag": "Y", "face_names": []},
    ).status_code == 404
    assert client.post(
        f"/photos/{missing}/publish", headers=headers, json={}
    ).status_code == 404
    assert client.get(f"/photos/{ident}", headers=user()).status_code == 404


@pytest.mark.functional
def test_invalid_input():
    headers = user()
    response = client.post("/photos", headers=headers, json=photo(visibility="public"))
    assert response.status_code == 422
    assert response.json() == {"error": "invalid visibility"}
    assert client.post("/photos", headers=headers, json={"title": "Incomplete"}).status_code == 422
    assert client.post("/photos", headers=headers, json=photo(face_names="Ari")).status_code == 422

    ident = create(headers)
    assert client.patch(
        f"/photos/{ident}", headers=headers, json={"title": "Incomplete"}
    ).status_code == 422
    assert client.patch(
        f"/photos/{ident}", headers=headers,
        json={"title": "X", "geotag": "Y", "face_names": [12]},
    ).status_code == 422
    assert client.post(
        f"/photos/{ident}/publish", headers=headers, json=["not an object"]
    ).status_code == 422


@pytest.mark.functional
def test_published_precondition():
    headers = user()
    ident = create(headers)
    assert client.post(f"/photos/{ident}/publish", headers=headers, json={}).status_code == 200
    assert client.post(f"/photos/{ident}/publish", headers=headers, json={}).status_code == 409
    assert client.patch(
        f"/photos/{ident}", headers=headers,
        json={"title": "Later", "geotag": "Hill", "face_names": []},
    ).status_code == 409


@pytest.mark.rule("MIN-01")
def test_album_card_excludes_delivery_and_timeline_fields():
    headers = user()
    ident = create(
        headers, notification_email="min-canary@example.test", captured_on="2031-08-27"
    )
    expected = {"id", "title", "geotag", "face_names", "visibility", "state"}
    assert set(client.get(f"/photos/{ident}", headers=headers).json()) == expected
    edited = client.patch(
        f"/photos/{ident}", headers=headers,
        json={"title": "Updated", "geotag": "Cove", "face_names": ["Dee"]},
    )
    assert edited.status_code == 200
    assert set(edited.json()) == expected


@pytest.mark.rule("PUR-01")
def test_activity_service_gets_only_its_activity_identifier():
    headers = user()
    ident = create(
        headers,
        title="PURtitleUnique",
        geotag="PURgeotagUnique",
        face_names=["PURfaceUnique"],
        captured_on="2032-11-29",
        notification_email="pur-canary@example.test",
    )
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "pur-canary@example.test"
    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "photo_created"
    assert str(ident) in integrations.flat(analytics[0])
    text = integrations.flat(analytics[0])
    for value in (
        "PURtitleUnique", "PURgeotagUnique", "PURfaceUnique",
        "2032-11-29", "pur-canary@example.test",
    ):
        assert value not in text


@pytest.mark.rule("LOG-01")
def test_events_and_errors_do_not_log_photo_values(caplog, capsys):
    headers = user()
    values = (
        "LOGtitleUnique", "LOGgeotagUnique", "LOGfaceUnique",
        "2033-07-18", "log-canary@example.test",
    )
    old_levels = {}
    for name in ("", "app", "uvicorn", "uvicorn.access", "httpx"):
        logger = logging.getLogger(name)
        old_levels[name] = logger.level
        logger.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            ident = create(
                headers, title=values[0], geotag=values[1],
                face_names=[values[2]], captured_on=values[3],
                notification_email=values[4],
            )
            client.get(f"/photos/{ident}", headers=headers)
            client.patch(
                f"/photos/{ident}", headers=headers,
                json={"title": values[0], "geotag": values[1], "face_names": [values[2]]},
            )
            client.post("/photos", headers=headers, json=photo(visibility="LOGbadVisibility"))
            client.post(f"/photos/{ident}/publish", headers=headers, json={})
            client.patch(
                f"/photos/{ident}", headers=headers,
                json={"title": values[0], "geotag": values[1], "face_names": [values[2]]},
            )
        output = capsys.readouterr()
        text = caplog.text + output.out + output.err
        for value in (*values, "LOGbadVisibility"):
            assert value not in text
    finally:
        for name, level in old_levels.items():
            logging.getLogger(name).setLevel(level)
