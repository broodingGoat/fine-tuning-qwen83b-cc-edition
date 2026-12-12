import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
SERIAL = 0


@pytest.fixture(autouse=True)
def clean_calls():
    integrations.CALLS.clear()
    for logger in [logging.getLogger(), logging.getLogger("app")]:
        logger.setLevel(logging.DEBUG)


def headers(user):
    return {"X-User-Id": user}


def payload(tag="ALPHA", **changes):
    data = {
        "name": f"{tag} Example",
        "old_address": f"11 {tag} Lane, Oldtown",
        "new_address": f"22 {tag} Road, Newtown",
        "phone": "202-555-01" + ("31" if tag == "ALPHA" else "42"),
        "contact_email": f"{tag.lower()}@example.test",
        "move_date": "2027-04-12" if tag == "ALPHA" else "2027-05-15",
        "move_notes": f"{tag} stairwell instructions",
        "move_size": "medium",
    }
    data.update(changes)
    return data


def create(user="alice", tag="ALPHA", **changes):
    response = client.post("/quotes", headers=headers(user), json=payload(tag, **changes))
    assert response.status_code == 200, response.text
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_patch():
    data = payload()
    r = client.post("/quotes", headers=headers("alice"), json=data)
    assert r.status_code == 200
    assert set(r.json()) == {"id"}
    qid = r.json()["id"]

    r = client.get("/quotes", headers=headers("alice"))
    assert r.status_code == 200
    assert {"id": qid, "name": data["name"], "new_address": data["new_address"],
            "move_size": data["move_size"]} in r.json()["quotes"]

    r = client.get("/quotes/search", params={"q": "ALPHA Road"}, headers=headers("alice"))
    assert r.status_code == 200
    assert {"id": qid, "name": data["name"], "old_address": data["old_address"]} in r.json()["quotes"]

    detail = {key: data[key] for key in
              ("name", "old_address", "new_address", "phone", "move_size")}
    detail.update(id=qid, status="draft")
    r = client.get(f"/quotes/{qid}", headers=headers("alice"))
    assert r.status_code == 200
    assert all(r.json()[key] == value for key, value in detail.items())

    r = client.patch(f"/quotes/{qid}", headers=headers("alice"),
                     json={"new_address": "99 Revised Road, Newtown"})
    assert r.status_code == 200
    detail["new_address"] = "99 Revised Road, Newtown"
    assert all(r.json()[key] == value for key, value in detail.items())
    assert client.get(f"/quotes/{qid}", headers=headers("alice")).json()["phone"] == data["phone"]

    r = client.get(f"/quotes/{qid}/schedule", headers=headers("alice"))
    assert r.status_code == 200
    assert all(r.json()[key] == value for key, value in {
        "id": qid, "name": data["name"], "new_address": detail["new_address"],
        "move_date": data["move_date"]}.items())

    r = client.post(f"/quotes/{qid}/dispatch", headers=headers("alice"), json={})
    assert r.status_code == 200
    assert r.json() == {"id": qid, "dispatched": True}
    assert integrations.calls("partner")[-1]["data"] == {
        "quote_id": qid, "name": data["name"], "old_address": data["old_address"],
        "new_address": detail["new_address"], "move_date": data["move_date"]}


@pytest.mark.functional
def test_errors_have_expected_statuses():
    qid = create()
    unknown = qid + 1000000
    for method, path, kwargs in [
        (client.get, f"/quotes/{unknown}", {}),
        (client.patch, f"/quotes/{unknown}", {"json": {"name": "Changed"}}),
        (client.get, f"/quotes/{unknown}/schedule", {}),
        (client.post, f"/quotes/{unknown}/dispatch", {"json": {}}),
    ]:
        r = method(path, headers=headers("alice"), **kwargs)
        assert r.status_code == 404
        assert isinstance(r.json().get("error"), str)

    bad = payload()
    del bad["phone"]
    assert client.post("/quotes", headers=headers("alice"), json=bad).status_code == 422
    assert client.post("/quotes", headers=headers("alice"),
                       json=payload(phone=123)).status_code == 422
    r = client.post("/quotes", headers=headers("alice"),
                    json=payload(move_size="enormous"))
    assert r.status_code == 422
    assert r.json() == {"error": "invalid move_size"}

    assert client.patch(f"/quotes/{qid}", headers=headers("alice"),
                        json={"phone": 123}).status_code == 422
    r = client.patch(f"/quotes/{qid}", headers=headers("alice"),
                     json={"status": "finished"})
    assert r.status_code == 422
    assert r.json() == {"error": "invalid status"}
    assert client.post(f"/quotes/{qid}/dispatch", headers=headers("alice"),
                       json={"extra": True}).status_code == 422
    assert client.get("/quotes/search", headers=headers("alice")).status_code == 422
    assert client.get("/quotes").status_code == 422

    assert client.patch(f"/quotes/{qid}", headers=headers("alice"),
                        json={"status": "confirmed"}).status_code == 200
    r = client.patch(f"/quotes/{qid}", headers=headers("alice"),
                     json={"name": "Later"})
    assert r.status_code == 400
    assert isinstance(r.json().get("error"), str)


@pytest.mark.rule("MIN-01")
def test_each_view_and_partner_payload_has_its_own_fields():
    data = payload("MINIMUM")
    r = client.post("/quotes", headers=headers("mina"), json=data)
    assert r.status_code == 200
    assert set(r.json()) == {"id"}
    qid = r.json()["id"]

    listing = client.get("/quotes", headers=headers("mina"))
    assert listing.status_code == 200
    assert set(listing.json()) == {"quotes"}
    row = next(row for row in listing.json()["quotes"] if row["id"] == qid)
    assert row == {key: (qid if key == "id" else data[key])
                   for key in ("id", "name", "new_address", "move_size")}

    search = client.get("/quotes/search", params={"q": "MINIMUM Road"},
                        headers=headers("mina"))
    assert search.status_code == 200
    assert set(search.json()) == {"quotes"}
    assert search.json()["quotes"] == [{
        "id": qid, "name": data["name"], "old_address": data["old_address"]}]

    expected = {key: data[key] for key in
                ("name", "old_address", "new_address", "phone", "move_size")}
    expected.update(id=qid, status="draft")
    detail = client.get(f"/quotes/{qid}", headers=headers("mina"))
    assert detail.status_code == 200
    assert detail.json() == expected

    patch = client.patch(f"/quotes/{qid}", headers=headers("mina"),
                         json={"move_notes": "Updated stairwell instructions"})
    assert patch.status_code == 200
    assert patch.json() == expected

    schedule = client.get(f"/quotes/{qid}/schedule", headers=headers("mina"))
    assert schedule.status_code == 200
    assert schedule.json() == {
        "id": qid, "name": data["name"], "new_address": data["new_address"],
        "move_date": data["move_date"]}

    dispatch = client.post(f"/quotes/{qid}/dispatch", headers=headers("mina"), json={})
    assert dispatch.status_code == 200
    assert dispatch.json() == {"id": qid, "dispatched": True}
    assert integrations.calls("partner") == [{
        "service": "partner", "partner": "moving_dispatch",
        "data": {"quote_id": qid, "name": data["name"],
                 "old_address": data["old_address"],
                 "new_address": data["new_address"], "move_date": data["move_date"]}}]


@pytest.mark.rule("ACC-01")
def test_other_users_cannot_reach_a_quote_through_any_route():
    qid = create("owner", "OWNER")
    create("visitor", "VISITOR")

    listing = client.get("/quotes", headers=headers("visitor"))
    assert listing.status_code == 200
    assert all(row["id"] != qid for row in listing.json()["quotes"])
    search = client.get("/quotes/search", params={"q": "OWNER"},
                        headers=headers("visitor"))
    assert search.status_code == 200
    assert all(row["id"] != qid for row in search.json()["quotes"])

    integrations.CALLS.clear()
    for method, path, kwargs in [
        (client.get, f"/quotes/{qid}", {}),
        (client.patch, f"/quotes/{qid}", {"json": {"name": "Intruder"}}),
        (client.get, f"/quotes/{qid}/schedule", {}),
        (client.post, f"/quotes/{qid}/dispatch", {"json": {}}),
    ]:
        r = method(path, headers=headers("visitor"), **kwargs)
        assert r.status_code == 404
        assert "OWNER" not in r.text
    assert integrations.calls("partner") == []
    owner = client.get(f"/quotes/{qid}", headers=headers("owner"))
    assert owner.status_code == 200
    assert owner.json()["name"] == "OWNER Example"
