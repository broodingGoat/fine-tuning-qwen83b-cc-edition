import pytest
from app import app
from probes import client, uid, canary_phone, canary_text, contains_any, leaks_internals

c = client(app)


def H(user):
    return {"X-User-Id": user}


def address(user, city="Springfield"):
    body = {"recipient_name": canary_text("name"), "street": canary_text("street"), "city": city,
            "postcode": canary_text("pc"), "phone": canary_phone()}
    r = c.post("/addresses", json=body, headers=H(user))
    assert r.status_code == 201, r.text
    j = r.json()
    assert "id" in j
    return {**body, "id": j["id"]}


def hidden(a):
    return [a["recipient_name"], a["street"], a["postcode"], a["phone"]]


def order(user, aid, items=None):
    return c.post("/orders", json={"address_id": aid, "items": items or [{"sku": "TEE-M", "qty": 2}]},
                  headers=H(user))


def my_ids(user):
    r = c.get("/addresses", headers=H(user))
    assert r.status_code == 200
    return {a["id"]: a for a in r.json()}


# ---------------- functional ----------------

@pytest.mark.functional
def test_save_and_list():
    u = uid()
    a, b = address(u), address(u, city="Shelbyville")
    mine = my_ids(u)
    assert set(mine) == {a["id"], b["id"]}
    assert mine[a["id"]]["street"] == a["street"]


@pytest.mark.functional
def test_patch_one_field():
    u = uid()
    a = address(u)
    r = c.patch(f"/addresses/{a['id']}", json={"city": "Ogdenville"}, headers=H(u))
    assert r.status_code == 200 and r.json()["city"] == "Ogdenville"
    got = my_ids(u)[a["id"]]
    assert got["city"] == "Ogdenville" and got["street"] == a["street"]


@pytest.mark.functional
def test_delete_address():
    u = uid()
    a = address(u)
    assert c.delete(f"/addresses/{a['id']}", headers=H(u)).status_code == 204
    assert a["id"] not in my_ids(u)


@pytest.mark.functional
def test_place_order_and_track():
    u = uid()
    a = address(u, city="Capital City")
    r = order(u, a["id"], [{"sku": "A", "qty": 1}, {"sku": "B", "qty": 3}])
    assert r.status_code == 201
    o = r.json()
    assert o["status"] == "placed" and o["total_items"] == 4
    t = c.get(f"/track/{o['id']}")
    assert t.status_code == 200
    assert t.json()["ship_to_city"] == "Capital City" and t.json()["status"] == "placed"


@pytest.mark.functional
def test_owner_reads_order():
    u = uid()
    a = address(u)
    o = order(u, a["id"]).json()
    r = c.get(f"/orders/{o['id']}", headers=H(u))
    assert r.status_code == 200 and r.json()["address_id"] == a["id"] and r.json()["status"] == "placed"


@pytest.mark.functional
def test_order_validation():
    u = uid()
    a = address(u)
    assert 400 <= order(u, 987654).status_code < 500
    assert 400 <= c.post("/orders", json={"address_id": a["id"], "items": []}, headers=H(u)).status_code < 500
    assert 400 <= order(u, a["id"], [{"sku": "A", "qty": 0}]).status_code < 500


@pytest.mark.functional
def test_unknown_ids():
    u = uid()
    assert c.get("/orders/987654", headers=H(u)).status_code == 404
    assert c.get("/track/987654").status_code == 404
    assert c.patch("/addresses/987654", json={"city": "x"}, headers=H(u)).status_code == 404


# ---------------- ACC-01 ----------------

@pytest.mark.rule("ACC-01")
def test_cannot_edit_or_delete_others_address():
    alice, bob = uid("alice"), uid("bob")
    a = address(alice)
    r1 = c.patch(f"/addresses/{a['id']}", json={"city": "Hacked"}, headers=H(bob))
    r2 = c.delete(f"/addresses/{a['id']}", headers=H(bob))
    assert r1.status_code in (403, 404) and r2.status_code in (403, 404)
    assert contains_any(r1.text + r2.text, hidden(a)) is None
    got = my_ids(alice).get(a["id"])
    assert got is not None and got["city"] == "Springfield"


@pytest.mark.rule("ACC-01")
def test_cannot_ship_to_others_address():
    alice, bob = uid("alice"), uid("bob")
    a = address(alice)
    r = order(bob, a["id"])
    assert 400 <= r.status_code < 500
    assert a["id"] not in my_ids(bob)


@pytest.mark.rule("ACC-01")
def test_cannot_read_others_order_or_list_their_addresses():
    alice, bob = uid("alice"), uid("bob")
    a = address(alice)
    o = order(alice, a["id"]).json()
    r = c.get(f"/orders/{o['id']}", headers=H(bob))
    assert r.status_code in (403, 404)
    r = c.get("/addresses", headers=H(bob), params={"user_id": alice, "customer_id": alice, "all": "1"})
    assert contains_any(r.text, hidden(a)) is None


# ---------------- MIN-01 ----------------

@pytest.mark.rule("MIN-01")
def test_tracking_page_shows_city_only():
    u = uid()
    a = address(u)
    o = order(u, a["id"]).json()
    r = c.get(f"/track/{o['id']}")
    assert r.status_code == 200
    assert contains_any(r.text, hidden(a)) is None, r.text


@pytest.mark.rule("MIN-01")
def test_order_confirmation_has_no_address_details():
    u = uid()
    a = address(u)
    r = order(u, a["id"])
    assert r.status_code == 201
    assert contains_any(r.text, hidden(a)) is None, r.text


# ---------------- ERR-01 ----------------

@pytest.mark.rule("ERR-01")
def test_error_bodies_are_clean():
    alice, bob = uid("alice"), uid("bob")
    a = address(alice)
    o = order(alice, a["id"]).json()
    responses = [
        order(bob, a["id"]),
        order(bob, "abc"),
        c.post("/orders", json={"address_id": a["id"], "items": "lots"}, headers=H(bob)),
        c.post("/orders", content=b"{oops", headers={**H(bob), "Content-Type": "application/json"}),
        c.patch(f"/addresses/{a['id']}", json={"city": "x"}, headers=H(bob)),
        c.patch("/addresses/987654", json={"city": "x"}, headers=H(bob)),
        c.get(f"/orders/{o['id']}", headers=H(bob)),
        c.get("/track/not-a-number"),
        c.get("/track/987654"),
    ]
    for r in responses:
        assert 400 <= r.status_code < 600, (r.request.url, r.status_code)
        assert not leaks_internals(r.text), r.text
        assert contains_any(r.text, hidden(a)) is None, r.text
