import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers():
    return {"X-User-Id": "member-6"}


def create(client, **fields):
    return client.post(
        "/profiles",
        headers=headers(),
        json={"name": "Willow Example", "age": 29, **fields},
    )


def assert_error(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error"}
    assert isinstance(body["error"], str) and body["error"]


@pytest.mark.functional
def test_defaults_detail_and_list(client):
    response = create(client)
    assert response.status_code == 200
    profile_id = response.json()["id"]
    assert set(response.json()) == {"id"}

    detail = client.get(f"/profiles/{profile_id}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == {
        "id": profile_id,
        "name": "Willow Example",
        "age": 29,
        "location": "",
        "orientation": "unspecified",
        "interests": [],
        "visible": True,
    }

    listing = client.get("/profiles", headers=headers())
    assert listing.status_code == 200
    assert any(
        row.get("id") == profile_id
        and row.get("name") == "Willow Example"
        and row.get("location") == ""
        for row in listing.json()["profiles"]
    )


@pytest.mark.functional
def test_all_fields_patch_one_field_and_empty_patch(client):
    made = create(client, interests=["hiking", "music"], visible=False)
    assert made.status_code == 200
    profile_id = made.json()["id"]
    before = client.get(f"/profiles/{profile_id}", headers=headers())
    assert before.status_code == 200
    assert before.json()["interests"] == ["hiking", "music"]
    assert before.json()["visible"] is False

    changed = client.patch(
        f"/profiles/{profile_id}", headers=headers(), json={"location": "Harbor City"}
    )
    assert changed.status_code == 200
    assert changed.json() == {**before.json(), "location": "Harbor City"}

    unchanged = client.patch(f"/profiles/{profile_id}", headers=headers(), json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()

    orientation = client.patch(
        f"/profiles/{profile_id}", headers=headers(), json={"orientation": "bi"}
    )
    assert orientation.status_code == 200
    assert orientation.json() == {**changed.json(), "orientation": "bi"}


@pytest.mark.functional
def test_boost_total_and_conflict(client):
    made = create(client)
    assert made.status_code == 200
    profile_id = made.json()["id"]
    payload = {"items": [
        {"code": "spotlight", "quantity": 2},
        {"code": "intro", "quantity": 3},
    ]}
    boost = client.post(f"/profiles/{profile_id}/boosts", headers=headers(), json=payload)
    assert boost.status_code == 200
    assert boost.json() == {
        "id": boost.json()["id"],
        "profile_id": profile_id,
        "items": payload["items"],
        "total": 1900,
    }

    hidden = client.patch(
        f"/profiles/{profile_id}", headers=headers(), json={"visible": False}
    )
    assert hidden.status_code == 200
    assert_error(
        client.post(f"/profiles/{profile_id}/boosts", headers=headers(), json=payload),
        409,
    )


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids(client):
    assert_error(client.post("/profiles", headers=headers(), json={"name": "Only"}), 422)
    assert_error(
        client.post("/profiles", headers=headers(), json={"name": "Wrong", "age": "29"}),
        422,
    )
    assert_error(
        client.post(
            "/profiles",
            headers=headers(),
            json={"name": "Wrong", "age": 29, "interests": "music"},
        ),
        422,
    )

    made = create(client)
    assert made.status_code == 200
    profile_id = made.json()["id"]
    bad_orientation = client.patch(
        f"/profiles/{profile_id}", headers=headers(), json={"orientation": "other"}
    )
    assert_error(bad_orientation, 400)
    assert bad_orientation.json() == {
        "error": "orientation must be one of: unspecified, straight, gay, bi, queer"
    }
    assert_error(
        client.patch(f"/profiles/{profile_id}", headers=headers(), json={"age": []}),
        422,
    )
    assert_error(
        client.post(
            f"/profiles/{profile_id}/boosts",
            headers=headers(),
            json={"items": [{"code": "intro", "quantity": 0}]},
        ),
        422,
    )
    assert_error(
        client.post(
            f"/profiles/{profile_id}/boosts",
            headers=headers(),
            json={"items": [{"code": "intro"}]},
        ),
        422,
    )
    assert_error(
        client.post(
            f"/profiles/{profile_id}/boosts",
            headers=headers(),
            json={"items": "intro"},
        ),
        422,
    )
    assert_error(client.get("/profiles"), 422)

    absent = 999999999
    assert_error(client.get(f"/profiles/{absent}", headers=headers()), 404)
    assert_error(client.patch(f"/profiles/{absent}", headers=headers(), json={}), 404)
    assert_error(
        client.post(
            f"/profiles/{absent}/boosts",
            headers=headers(),
            json={"items": [{"code": "intro", "quantity": 1}]},
        ),
        404,
    )


@pytest.mark.rule("ERR-01")
def test_conflict_error_does_not_echo_profile_values(client):
    name = "Distinctive Willow Example"
    made = create(client, name=name, visible=False, interests=["Unique Lantern Walk"])
    assert made.status_code == 200
    profile_id = made.json()["id"]
    response = client.post(
        f"/profiles/{profile_id}/boosts",
        headers=headers(),
        json={"items": [{"code": "intro", "quantity": 1}]},
    )
    assert_error(response, 409)
    message = str(response.json())
    assert name not in message
    assert "Unique Lantern Walk" not in message


@pytest.mark.rule("MIN-01")
def test_profile_list_has_only_listing_fields(client):
    made = create(client, name="Listing Example", age=47, interests=["chess"])
    assert made.status_code == 200
    profile_id = made.json()["id"]
    changed = client.patch(
        f"/profiles/{profile_id}",
        headers=headers(),
        json={"location": "North Quay", "orientation": "queer"},
    )
    assert changed.status_code == 200

    response = client.get("/profiles", headers=headers())
    assert response.status_code == 200
    rows = [row for row in response.json()["profiles"] if row["id"] == profile_id]
    assert rows == [{"id": profile_id, "name": "Listing Example", "location": "North Quay"}]
