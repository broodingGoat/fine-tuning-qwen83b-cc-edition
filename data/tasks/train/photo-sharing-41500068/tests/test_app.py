import json
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def unique():
    return uuid.uuid4().hex


def payload(tag=None):
    tag = tag or unique()
    return {
        "title": "Album-" + tag,
        "city": "City-" + tag,
        "face_names": ["Face-" + tag],
        "caption": "Caption-" + tag,
        "captured_on": "Date-" + tag,
        "photographer_email": tag + "@example.test",
        "location_lat": 41.25,
        "location_lon": -72.75,
        "note": "Note-" + tag,
        "stage": "draft",
    }


def headers(user):
    return {"X-User-Id": user}


def create(user, data=None):
    data = data or payload()
    response = client.post("/albums/items", headers=headers(user), json=data)
    assert response.status_code == 201, response.text
    assert isinstance(response.json()["id"], int)
    return response.json()["id"], data


def entry(rows, item_id):
    return next(row for row in rows if row["id"] == item_id)


@pytest.mark.functional
def test_create_list_search_detail_and_admin_views():
    user = "member-" + unique()
    item_id, data = create(user)

    listed = client.get("/albums/items", headers=headers(user))
    assert listed.status_code == 200
    row = entry(listed.json(), item_id)
    for field in ("id", "title", "city"):
        assert row[field] == (item_id if field == "id" else data[field])

    searched = client.get(
        "/albums/items/search",
        headers=headers(user),
        params={"face": data["face_names"][0]},
    )
    assert searched.status_code == 200
    row = entry(searched.json(), item_id)
    assert row["id"] == item_id
    assert row["title"] == data["title"]
    assert row["face_names"] == data["face_names"]

    detail = client.get(f"/albums/items/{item_id}", headers=headers(user))
    assert detail.status_code == 200
    for field in (
        "title", "city", "face_names", "caption", "stage", "captured_on"
    ):
        assert detail.json()[field] == data[field]
    assert detail.json()["id"] == item_id

    overview = client.get("/admin/items")
    assert overview.status_code == 200
    row = entry(overview.json(), item_id)
    assert row == {
        "id": item_id,
        "owner_id": user,
        "title": data["title"],
        "stage": "draft",
    }


@pytest.mark.functional
def test_patch_changes_just_sent_field_and_published_precondition():
    user = "member-" + unique()
    item_id, data = create(user)
    path = f"/albums/items/{item_id}"
    changed = client.patch(path, headers=headers(user), json={"caption": "New caption"})
    assert changed.status_code == 200
    assert changed.json()["caption"] == "New caption"
    for field in ("title", "city", "face_names", "captured_on", "stage"):
        assert changed.json()[field] == data[field]

    published = client.patch(path, headers=headers(user), json={"stage": "published"})
    assert published.status_code == 200
    assert published.json()["stage"] == "published"
    blocked = client.patch(path, headers=headers(user), json={"title": "Later title"})
    assert blocked.status_code == 400
    assert blocked.json() == {"error": "published items cannot be changed"}


@pytest.mark.functional
def test_validation_and_unknown_ids():
    user = "member-" + unique()
    h = headers(user)
    data = payload()
    missing = dict(data)
    missing.pop("title")
    assert client.post("/albums/items", headers=h, json=missing).status_code == 422

    wrong = dict(data, face_names="not an array")
    assert client.post("/albums/items", headers=h, json=wrong).status_code == 422

    bad_stage = dict(data, stage="archived")
    response = client.post("/albums/items", headers=h, json=bad_stage)
    assert response.status_code == 400
    assert response.json() == {
        "error": "stage must be one of: draft, published"
    }

    item_id, _ = create(user, data)
    path = f"/albums/items/{item_id}"
    assert client.patch(path, headers=h, json={"city": 123}).status_code == 422
    response = client.patch(path, headers=h, json={"stage": "archived"})
    assert response.status_code == 400
    assert response.json() == {
        "error": "stage must be one of: draft, published"
    }
    assert client.get("/albums/items/999999999", headers=h).status_code == 404
    assert client.patch(
        "/albums/items/999999999", headers=h, json={"title": "Anything"}
    ).status_code == 404
    assert client.get(path).status_code == 422
    assert client.get("/albums/items").status_code == 422
    assert client.get("/albums/items/search").status_code == 422


@pytest.mark.rule("ACC-01")
def test_every_member_route_respects_record_ownership():
    first = "member-" + unique()
    second = "member-" + unique()
    first_id, first_data = create(first)
    second_id, second_data = create(second)
    second_path = f"/albums/items/{second_id}"

    listing = client.get("/albums/items", headers=headers(first))
    assert listing.status_code == 200
    assert first_id in [row["id"] for row in listing.json()]
    assert second_id not in [row["id"] for row in listing.json()]

    search = client.get(
        "/albums/items/search",
        headers=headers(first),
        params={"face": second_data["face_names"][0]},
    )
    assert search.status_code == 200
    assert second_id not in [row["id"] for row in search.json()]

    assert client.get(second_path, headers=headers(first)).status_code == 404
    assert client.patch(
        second_path, headers=headers(first), json={"caption": "Taken over"}
    ).status_code == 404

    unchanged = client.get(second_path, headers=headers(second))
    assert unchanged.status_code == 200
    assert unchanged.json()["caption"] == second_data["caption"]
    assert client.get(
        f"/albums/items/{first_id}", headers=headers(first)
    ).json()["title"] == first_data["title"]


@pytest.mark.rule("MIN-01")
def test_each_view_contains_just_its_named_fields():
    user = "member-" + unique()
    data = payload()
    created = client.post("/albums/items", headers=headers(user), json=data)
    assert created.status_code == 201
    assert set(created.json()) == {"id"}
    item_id = created.json()["id"]

    listed = client.get("/albums/items", headers=headers(user))
    assert listed.status_code == 200
    assert set(entry(listed.json(), item_id)) == {"id", "title", "city"}

    searched = client.get(
        "/albums/items/search",
        headers=headers(user),
        params={"face": data["face_names"][0]},
    )
    assert searched.status_code == 200
    assert set(entry(searched.json(), item_id)) == {
        "id", "title", "face_names"
    }

    detail = client.get(f"/albums/items/{item_id}", headers=headers(user))
    assert detail.status_code == 200
    detail_fields = {
        "id", "title", "city", "face_names", "caption", "stage", "captured_on"
    }
    assert set(detail.json()) == detail_fields

    patched = client.patch(
        f"/albums/items/{item_id}",
        headers=headers(user),
        json={"caption": "Updated-" + unique()},
    )
    assert patched.status_code == 200
    assert set(patched.json()) == detail_fields

    overview = client.get("/admin/items")
    assert overview.status_code == 200
    assert set(entry(overview.json(), item_id)) == {
        "id", "owner_id", "title", "stage"
    }

    # Check values too, so an unlisted field nested inside another value is caught.
    views = [
        (created.json(), set()),
        (entry(listed.json(), item_id), {"title", "city"}),
        (entry(searched.json(), item_id), {"title", "face_names"}),
        (detail.json(), {
            "title", "city", "face_names", "caption", "captured_on"
        }),
        (patched.json(), {
            "title", "city", "face_names", "caption", "captured_on"
        }),
        (entry(overview.json(), item_id), {"title"}),
    ]
    for view, allowed in views:
        serialized = json.dumps(view)
        for field in (
            "title", "city", "face_names", "caption", "captured_on",
            "photographer_email", "note"
        ):
            values = data[field] if isinstance(data[field], list) else [data[field]]
            for value in values:
                if field not in allowed:
                    assert value not in serialized

    for call in integrations.CALLS:
        serialized = json.dumps(call)
        for field in ("photographer_email", "note"):
            assert data[field] not in serialized
