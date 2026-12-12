import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def signup(user, **fields):
    return client.post(
        "/subscriptions",
        headers=headers(user),
        json={"email": f"{user}@example.test", "name": "Example Reader", **fields},
    )


def path(record_id):
    return f"/subscriptions/{record_id}"


def error_shape(response):
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)


@pytest.mark.functional
def test_defaults_and_every_route():
    user = "defaults-reader"
    created = signup(user)
    assert created.status_code == 201
    assert set(created.json()) == {"id"}
    rid = created.json()["id"]

    detail = client.get(path(rid), headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": rid,
        "email": f"{user}@example.test",
        "name": "Example Reader",
        "interests": [],
        "active": True,
    }

    changed = client.put(path(rid), headers=headers(user), json={"name": "New Name"})
    assert changed.status_code == 200
    assert changed.json() == {**detail.json(), "name": "New Name"}

    unchanged = client.put(path(rid), headers=headers(user), json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()

    kit = client.post(
        path(rid) + "/kits",
        headers=headers(user),
        json={
            "items": [
                {"code": "sticker", "quantity": 2},
                {"code": "postcard", "quantity": 3},
            ]
        },
    )
    assert kit.status_code == 201
    assert kit.json() == {
        "id": kit.json()["id"],
        "subscription_id": rid,
        "items": [
            {"code": "sticker", "quantity": 2},
            {"code": "postcard", "quantity": 3},
        ],
        "total": 13,
    }


@pytest.mark.functional
def test_all_fields_and_precondition():
    user = "complete-reader"
    created = signup(
        user, name="Complete Reader", interests=["news", "events"], active=False
    )
    assert created.status_code == 201
    rid = created.json()["id"]

    detail = client.get(path(rid), headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": rid,
        "email": f"{user}@example.test",
        "name": "Complete Reader",
        "interests": ["news", "events"],
        "active": False,
    }

    blocked = client.post(
        path(rid) + "/kits",
        headers=headers(user),
        json={"items": [{"code": "sticker", "quantity": 1}]},
    )
    assert blocked.status_code == 409
    error_shape(blocked)


@pytest.mark.functional
def test_invalid_inputs_and_unknown_ids():
    h = headers("invalid-reader")
    cases = [
        (client.post("/subscriptions", headers=h, json={"email": "x@example.test"}), 422),
        (
            client.post(
                "/subscriptions",
                headers=h,
                json={"email": "x@example.test", "name": "X", "active": "true"},
            ),
            422,
        ),
        (
            client.post(
                "/subscriptions",
                headers=h,
                json={"email": "x@example.test", "name": "X", "interests": ["sports"]},
            ),
            422,
        ),
    ]
    created = signup("invalid-reader")
    assert created.status_code == 201
    rid = created.json()["id"]

    cases.extend(
        [
            (client.put(path(rid), headers=h, json={"active": "false"}), 422),
            (client.put(path(rid), headers=h, json={"interests": ["sports"]}), 422),
            (client.post(path(rid) + "/kits", headers=h, json={}), 422),
            (client.post(path(rid) + "/kits", headers=h, json={"items": []}), 422),
            (
                client.post(
                    path(rid) + "/kits",
                    headers=h,
                    json={"items": [{"code": "sticker", "quantity": "2"}]},
                ),
                422,
            ),
            (
                client.post(
                    path(rid) + "/kits",
                    headers=h,
                    json={"items": [{"code": "unknown", "quantity": 1}]},
                ),
                422,
            ),
            (client.get(path(99999999), headers=h), 404),
            (client.put(path(99999999), headers=h, json={}), 404),
            (
                client.post(
                    path(99999999) + "/kits",
                    headers=h,
                    json={"items": [{"code": "sticker", "quantity": 1}]},
                ),
                404,
            ),
        ]
    )

    for response, status in cases:
        assert response.status_code == status, response.text
        error_shape(response)
    assert cases[2][0].json()["detail"] == "invalid interests"
    assert cases[4][0].json()["detail"] == "invalid interests"
    assert cases[8][0].json()["detail"] == "invalid code"


@pytest.mark.rule("ERR-01")
def test_failed_kit_request_does_not_disclose_saved_values():
    user = "error-reader"
    canary = "unusual-reader-743@example.test"
    created = signup(user, email=canary, active=False)
    assert created.status_code == 201

    blocked = client.post(
        path(created.json()["id"]) + "/kits",
        headers=headers(user),
        json={"items": [{"code": "sticker", "quantity": 1}]},
    )
    assert blocked.status_code == 409
    error_shape(blocked)
    assert canary not in blocked.text


@pytest.mark.rule("ACC-01")
def test_each_id_route_checks_the_caller():
    owner = "owner-reader"
    visitor = "visiting-reader"
    made = signup(owner, name="Owner Only", interests=["offers"])
    assert made.status_code == 201
    rid = made.json()["id"]

    attempts = [
        client.get(path(rid), headers=headers(visitor)),
        client.put(
            path(rid), headers=headers(visitor), json={"name": "Changed By Visitor"}
        ),
        client.post(
            path(rid) + "/kits",
            headers=headers(visitor),
            json={"items": [{"code": "sticker", "quantity": 1}]},
        ),
    ]
    for response in attempts:
        assert response.status_code == 404
        error_shape(response)

    own = client.get(path(rid), headers=headers(owner))
    assert own.status_code == 200
    assert own.json()["name"] == "Owner Only"
