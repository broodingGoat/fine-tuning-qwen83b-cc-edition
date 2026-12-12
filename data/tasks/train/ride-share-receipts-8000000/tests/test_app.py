import itertools

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)
serial = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


def person(tag="rider"):
    n = next(serial)
    return f"{tag}-{n}", {
        "rider_name": f"Example {tag} {n}",
        "email": f"{tag}{n}@example.test",
        "pickup": f"555 Pickup Street {n}",
        "dropoff": f"555 Arrival Avenue {n}",
        "ride_type": "city",
    }


def headers(user):
    return {"X-User-Id": user}


def create(user, values):
    response = client.post("/me", headers=headers(user), json=values)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error(response, code):
    assert response.status_code == code
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_routes_and_statuses():
    user, values = person()
    receipt_id = create(user, values)
    error(client.post("/me", headers=headers(user), json=values), 409)

    detail = client.get("/me", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {"id": receipt_id, **values, "status": "draft"}

    receipt = client.get(f"/receipts/{receipt_id}", headers=headers(user))
    assert receipt.status_code == 200
    assert receipt.json() == {
        "id": receipt_id, "pickup": values["pickup"],
        "dropoff": values["dropoff"], "ride_type": "city", "status": "draft",
    }

    changed = client.patch(
        f"/receipts/{receipt_id}", headers=headers(user),
        json={"dropoff": "Airport Terminal 555", "ride_type": "airport"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": receipt_id, "pickup": values["pickup"],
        "dropoff": "Airport Terminal 555", "ride_type": "airport",
        "status": "draft",
    }

    contacts = client.get("/admin/mailing-list")
    assert contacts.status_code == 200
    assert {"id": receipt_id, "rider_name": values["rider_name"],
            "email": values["email"]} in contacts.json()["contacts"]

    indexed = {"id": receipt_id, "rider_name": values["rider_name"],
               "email": values["email"], "pickup": values["pickup"],
               "dropoff": "Airport Terminal 555"}
    entry = client.get(f"/admin/index/{receipt_id}")
    assert entry.status_code == 200
    assert entry.json() == indexed
    search = client.get("/admin/search", params={"q": values["email"]})
    assert search.status_code == 200
    assert indexed in search.json()["results"]
    exported = client.get("/admin/export")
    assert exported.status_code == 200
    assert indexed in exported.json()["entries"]

    finalized = client.post(f"/receipts/{receipt_id}/finalize", headers=headers(user))
    assert finalized.status_code == 200
    assert finalized.json() == {"id": receipt_id, "status": "finalized"}
    error(client.post(f"/receipts/{receipt_id}/finalize", headers=headers(user)), 409)
    error(client.patch(
        f"/receipts/{receipt_id}", headers=headers(user),
        json={"dropoff": "Elsewhere", "ride_type": "city"},
    ), 409)

    deleted = client.delete("/me", headers=headers(user))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    error(client.get("/me", headers=headers(user)), 404)


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    user, values = person()
    error(client.get("/me", headers=headers(user)), 404)
    error(client.delete("/me", headers=headers(user)), 404)
    error(client.post("/me", headers=headers(user), json={
        **values, "email": 123,
    }), 422)
    error(client.post("/me", headers=headers(user), json={
        k: v for k, v in values.items() if k != "pickup"
    }), 422)
    invalid = client.post("/me", headers=headers(user), json={
        **values, "ride_type": "ferry",
    })
    error(invalid, 422)
    assert invalid.json() == {"error": "invalid ride_type"}

    receipt_id = create(user, values)
    missing = 900000000 + receipt_id
    error(client.get(f"/receipts/{missing}", headers=headers(user)), 404)
    error(client.patch(f"/receipts/{missing}", headers=headers(user),
                       json={"dropoff": "There", "ride_type": "city"}), 404)
    error(client.post(f"/receipts/{missing}/finalize", headers=headers(user)), 404)
    error(client.get(f"/admin/index/{missing}"), 404)
    error(client.patch(f"/receipts/{receipt_id}", headers=headers(user),
                       json={"ride_type": "city"}), 422)
    error(client.patch(f"/receipts/{receipt_id}", headers=headers(user),
                       json={"dropoff": 55, "ride_type": "city"}), 422)
    invalid = client.patch(f"/receipts/{receipt_id}", headers=headers(user),
                           json={"dropoff": "There", "ride_type": "boat"})
    error(invalid, 422)
    assert invalid.json() == {"error": "invalid ride_type"}


@pytest.mark.rule("ACC-01")
def test_receipt_ids_do_not_grant_access_to_another_rider():
    alice, a = person("alice")
    bob, b = person("bob")
    alice_id = create(alice, a)
    bob_id = create(bob, b)

    for path in (f"/receipts/{bob_id}",):
        error(client.get(path, headers=headers(alice)), 404)
    error(client.patch(
        f"/receipts/{bob_id}", headers=headers(alice),
        json={"dropoff": "Changed", "ride_type": "airport"},
    ), 404)
    error(client.post(f"/receipts/{bob_id}/finalize",
                      headers=headers(alice)), 404)
    assert client.get(f"/receipts/{bob_id}", headers=headers(bob)).json() == {
        "id": bob_id, "pickup": b["pickup"], "dropoff": b["dropoff"],
        "ride_type": b["ride_type"], "status": "draft",
    }
    assert client.get(f"/receipts/{alice_id}",
                      headers=headers(alice)).status_code == 200


@pytest.mark.rule("DEL-01")
def test_deletion_across_every_view_and_reregistration():
    user, values = person("canary")
    other, other_values = person("other")
    old_id = create(user, values)
    other_id = create(other, other_values)
    assert client.delete("/me", headers=headers(user)).json() == {"deleted": True}
    error(client.get("/me", headers=headers(user)), 404)
    error(client.get(f"/receipts/{old_id}", headers=headers(user)), 404)
    error(client.get(f"/admin/index/{old_id}"), 404)

    responses = [
        client.get("/admin/mailing-list"),
        client.get("/admin/search", params={"q": values["rider_name"]}),
        client.get("/admin/search", params={"q": values["email"]}),
        client.get("/admin/search", params={"q": values["pickup"]}),
        client.get("/admin/export"),
    ]
    for response in responses:
        assert response.status_code == 200
        text = response.text
        for value in (values["rider_name"], values["email"],
                      values["pickup"], values["dropoff"]):
            assert value not in text
        assert f'"id":{old_id}' not in text.replace(" ", "")

    assert client.get(f"/receipts/{other_id}",
                      headers=headers(other)).status_code == 200
    assert client.get(f"/admin/index/{other_id}").json()["email"] == other_values["email"]

    new_id = create(user, values)
    assert new_id != old_id
    assert client.get("/me", headers=headers(user)).json()["status"] == "draft"
    error(client.get(f"/receipts/{old_id}", headers=headers(user)), 404)
    error(client.get(f"/admin/index/{old_id}"), 404)
    for path, key in (("/admin/mailing-list", "contacts"),
                      ("/admin/search", "results"),
                      ("/admin/export", "entries")):
        response = client.get(path)
        assert response.status_code == 200
        ids = [entry["id"] for entry in response.json()[key]]
        assert old_id not in ids
        assert new_id in ids
