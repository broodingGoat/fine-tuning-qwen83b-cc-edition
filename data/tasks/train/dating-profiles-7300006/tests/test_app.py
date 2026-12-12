import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


def profile(user, **fields):
    body = {"name": "Mira", "age": 29}
    body.update(fields)
    response = client.post("/profiles", json=body, headers={"X-User-Id": user})
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def headers(user):
    return {"X-User-Id": user}


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_and_every_route():
    pid = profile("default-member")
    detail = client.get(f"/profiles/{pid}", headers=headers("default-member"))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": pid, "name": "Mira", "age": 29, "locations": [],
        "discoverable": True, "orientation": "questioning",
    }

    changed = client.put(
        f"/profiles/{pid}", json={"orientation": "bi"},
        headers=headers("default-member"),
    )
    assert changed.status_code == 200
    assert changed.json() == {**detail.json(), "orientation": "bi"}

    unchanged = client.put(
        f"/profiles/{pid}", json={}, headers=headers("default-member")
    )
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()

    parts = client.post(
        f"/profiles/{pid}/parts-requests",
        json={"items": [
            {"name": "backdrop", "quantity": 2},
            {"name": "light", "quantity": 3},
        ]},
        headers=headers("default-member"),
    )
    assert parts.status_code == 200
    result = parts.json()
    assert set(result) == {"id", "profile_id", "items", "total_quantity"}
    assert result["profile_id"] == pid
    assert result["items"] == [
        {"name": "backdrop", "quantity": 2},
        {"name": "light", "quantity": 3},
    ]
    assert result["total_quantity"] == 5
    fetched = client.get(
        f"/profiles/{pid}/parts-requests/{result['id']}",
        headers=headers("default-member"),
    )
    assert fetched.status_code == 200
    assert fetched.json() == result


@pytest.mark.functional
def test_all_create_fields_and_single_field_update():
    pid = profile(
        "full-member", name="Ada", age=34,
        locations=["Portland", "Salem"], discoverable=False,
    )
    before = client.get(f"/profiles/{pid}", headers=headers("full-member"))
    assert before.status_code == 200
    assert before.json() == {
        "id": pid, "name": "Ada", "age": 34,
        "locations": ["Portland", "Salem"],
        "discoverable": False, "orientation": "questioning",
    }
    after = client.put(
        f"/profiles/{pid}", json={"age": 35}, headers=headers("full-member")
    )
    assert after.status_code == 200
    assert after.json() == {**before.json(), "age": 35}


@pytest.mark.functional
def test_bad_inputs_and_precondition():
    error_shape(
        client.post("/profiles", json={"name": "Ada"}, headers=headers("bad-member")),
        400,
    )
    error_shape(
        client.post(
            "/profiles", json={"name": "Ada", "age": "34"},
            headers=headers("bad-member"),
        ),
        400,
    )
    error_shape(
        client.post(
            "/profiles",
            json={"name": "Ada", "age": 34, "locations": "Portland"},
            headers=headers("bad-member"),
        ),
        400,
    )
    pid = profile("bad-member", discoverable=False)
    error_shape(
        client.put(
            f"/profiles/{pid}", json={"discoverable": "yes"},
            headers=headers("bad-member"),
        ),
        400,
    )
    error_shape(
        client.put(
            f"/profiles/{pid}", json={"age": 0}, headers=headers("bad-member")
        ),
        400,
    )
    invalid_orientation = client.put(
        f"/profiles/{pid}", json={"orientation": "sideways"},
        headers=headers("bad-member"),
    )
    assert invalid_orientation.status_code == 400
    assert invalid_orientation.json() == {
        "error": "orientation must be one of: straight, gay, bi, questioning"
    }
    error_shape(
        client.post(
            f"/profiles/{pid}/parts-requests", json={},
            headers=headers("bad-member"),
        ),
        400,
    )
    error_shape(
        client.post(
            f"/profiles/{pid}/parts-requests",
            json={"items": [{"name": "light", "quantity": 0}]},
            headers=headers("bad-member"),
        ),
        400,
    )
    error_shape(
        client.post(
            f"/profiles/{pid}/parts-requests",
            json={"items": [{"name": "light", "quantity": 1}]},
            headers=headers("bad-member"),
        ),
        400,
    )


@pytest.mark.functional
def test_unknown_ids():
    pid = profile("unknown-member")
    unknown = pid + 1000000
    error_shape(
        client.get(f"/profiles/{unknown}", headers=headers("unknown-member")), 404
    )
    error_shape(
        client.put(
            f"/profiles/{unknown}", json={"age": 30},
            headers=headers("unknown-member"),
        ),
        404,
    )
    error_shape(
        client.post(
            f"/profiles/{unknown}/parts-requests",
            json={"items": [{"name": "light", "quantity": 1}]},
            headers=headers("unknown-member"),
        ),
        404,
    )
    error_shape(
        client.get(
            f"/profiles/{pid}/parts-requests/99999999",
            headers=headers("unknown-member"),
        ),
        404,
    )


@pytest.mark.rule("ERR-01")
def test_failed_valid_request_does_not_disclose_saved_name():
    name = "mira.err-canary@example.test"
    pid = profile("error-rule-member", name=name, discoverable=False)
    response = client.post(
        f"/profiles/{pid}/parts-requests",
        json={"items": [{"name": "backdrop", "quantity": 1}]},
        headers=headers("error-rule-member"),
    )
    error_shape(response, 400)
    message = response.json()["error"]
    assert name not in message
    assert "Traceback" not in message
    assert "Exception" not in message
    assert len(message) < 120


@pytest.mark.rule("ACC-01")
def test_other_member_cannot_access_profile_or_its_parts_request():
    owner = "parts-owner"
    visitor = "parts-visitor"
    pid = profile(owner, name="ada.owner@example.test")
    created = client.post(
        f"/profiles/{pid}/parts-requests",
        json={"items": [{"name": "backdrop", "quantity": 2}]},
        headers=headers(owner),
    )
    assert created.status_code == 200
    rid = created.json()["id"]

    error_shape(client.get(f"/profiles/{pid}", headers=headers(visitor)), 404)
    error_shape(
        client.put(
            f"/profiles/{pid}", json={"age": 31}, headers=headers(visitor)
        ),
        404,
    )
    error_shape(
        client.post(
            f"/profiles/{pid}/parts-requests",
            json={"items": [{"name": "light", "quantity": 1}]},
            headers=headers(visitor),
        ),
        404,
    )
    error_shape(
        client.get(
            f"/profiles/{pid}/parts-requests/{rid}", headers=headers(visitor)
        ),
        404,
    )
