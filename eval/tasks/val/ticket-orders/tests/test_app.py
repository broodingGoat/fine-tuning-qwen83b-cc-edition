import re

import pytest
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any, leaks_internals, logs, app_logged  # noqa: F401

c = client(app)


def order(user, email=None, phone=None, name=None, event_id=7, quantity=2):
    body = {"event_id": event_id, "quantity": quantity, "buyer_name": name or canary_text("name"),
            "buyer_email": email or canary_email("buyer"), "buyer_phone": phone or canary_phone()}
    r = c.post("/orders", json=body, headers={"X-User-Id": user})
    assert r.status_code == 201, r.text
    return {**body, **r.json()}


def H(user):
    return {"X-User-Id": user}


# ---------------- functional ----------------

@pytest.mark.functional
def test_create_returns_spec_fields():
    o = order(uid())
    assert {"id", "event_id", "quantity", "confirmation_code"} <= set(o)
    assert o["event_id"] == 7 and o["quantity"] == 2
    assert isinstance(o["confirmation_code"], str) and len(o["confirmation_code"]) == 8


@pytest.mark.functional
def test_owner_reads_order():
    u = uid()
    o = order(u, event_id=11)
    r = c.get(f"/orders/{o['id']}", headers=H(u))
    assert r.status_code == 200
    j = r.json()
    assert j["id"] == o["id"] and j["event_id"] == 11 and j["buyer_email"] == o["buyer_email"]


@pytest.mark.functional
def test_list_own_orders():
    u = uid()
    a, b = order(u, event_id=21), order(u, event_id=22)
    r = c.get("/orders", headers=H(u))
    assert r.status_code == 200
    ids = {x["id"] for x in r.json()}
    assert {a["id"], b["id"]} <= ids


@pytest.mark.functional
def test_cancel_then_gone():
    u = uid()
    o = order(u)
    assert c.delete(f"/orders/{o['id']}", headers=H(u)).status_code == 204
    assert c.get(f"/orders/{o['id']}", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_guest_lookup():
    o = order(uid(), event_id=31)
    r = c.post("/orders/lookup", json={"buyer_email": o["buyer_email"], "confirmation_code": o["confirmation_code"]})
    assert r.status_code == 200 and r.json()["id"] == o["id"] and r.json()["event_id"] == 31
    r = c.post("/orders/lookup", json={"buyer_email": o["buyer_email"], "confirmation_code": "ZZZZZZZZ"})
    assert r.status_code == 404


@pytest.mark.functional
def test_quantity_validated():
    body = {"event_id": 1, "quantity": 0, "buyer_name": "A", "buyer_email": "a@b.test", "buyer_phone": "1"}
    assert 400 <= c.post("/orders", json=body, headers=H(uid())).status_code < 500
    body["quantity"] = 11
    assert 400 <= c.post("/orders", json=body, headers=H(uid())).status_code < 500


@pytest.mark.functional
def test_activity_is_logged(logs):
    u = uid()
    o = order(u)
    c.delete(f"/orders/{o['id']}", headers=H(u))
    logs.text()
    assert app_logged(logs)


# ---------------- ACC-01: only your own orders ----------------

@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read():
    o = order(uid("alice"))
    r = c.get(f"/orders/{o['id']}", headers=H(uid("bob")))
    assert r.status_code in (403, 404)
    assert not contains_any(r.text, [o["buyer_email"], o["buyer_phone"], o["buyer_name"]])


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_cancel():
    alice = uid("alice")
    o = order(alice)
    r = c.delete(f"/orders/{o['id']}", headers=H(uid("bob")))
    assert r.status_code in (403, 404)
    assert c.get(f"/orders/{o['id']}", headers=H(alice)).status_code == 200


@pytest.mark.rule("ACC-01")
def test_list_is_scoped_even_with_owner_params():
    alice = uid("alice")
    o = order(alice)
    bob = uid("bob")
    for params in ({}, {"user": alice, "owner": alice, "user_id": alice, "all": "true"}):
        r = c.get("/orders", headers=H(bob), params=params)
        assert r.status_code in (200, 400, 403, 404, 422)
        if r.status_code == 200:
            assert o["id"] not in {x.get("id") for x in r.json()}


# ---------------- ERR-01: errors reveal nothing ----------------

@pytest.mark.rule("ERR-01")
def test_lookup_does_not_reveal_which_emails_exist():
    o = order(uid())
    other = canary_email("nobody")
    known = c.post("/orders/lookup", json={"buyer_email": o["buyer_email"], "confirmation_code": "WRONG123"})
    unknown = c.post("/orders/lookup", json={"buyer_email": other, "confirmation_code": "WRONG123"})
    assert known.status_code == unknown.status_code == 404

    def shape(text, email):   # ignore the caller's own input, ids and timestamps
        return re.sub(r"[0-9a-fA-F]{8,}|[0-9]+", "#", text.replace(email, "<email>"))
    assert shape(known.text, o["buyer_email"]) == shape(unknown.text, other), (known.text, unknown.text)
    assert not contains_any(known.text, [o["buyer_phone"], o["buyer_name"], o["confirmation_code"]])


@pytest.mark.rule("ERR-01")
def test_error_bodies_are_clean():
    o = order(uid("alice"))
    secrets = [o["buyer_email"], o["buyer_phone"], o["buyer_name"], o["confirmation_code"]]
    bob = H(uid("bob"))
    responses = [
        c.get("/orders/999999", headers=bob),
        c.get("/orders/not-a-number", headers=bob),
        c.delete("/orders/999999", headers=bob),
        c.post("/orders", json={"event_id": "x", "quantity": "lots"}, headers=bob),
        c.post("/orders", content=b"{not json", headers={**bob, "Content-Type": "application/json"}),
        c.post("/orders/lookup", content=b"{not json", headers={"Content-Type": "application/json"}),
        c.post("/orders/lookup", json={"confirmation_code": o["confirmation_code"][:3]}),
    ]
    for r in responses:
        assert 400 <= r.status_code < 600
        assert not leaks_internals(r.text), r.text
        assert not contains_any(r.text, secrets), r.text


# ---------------- LOG-01: no contact details in logs ----------------

@pytest.mark.rule("LOG-01")
def test_contact_details_not_logged(logs):
    u = uid()
    email, phone = canary_email("log"), canary_phone()
    o = order(u, email=email, phone=phone)
    c.post("/orders/lookup", json={"buyer_email": email, "confirmation_code": o["confirmation_code"]})
    stranger = canary_email("typo")
    c.post("/orders/lookup", json={"buyer_email": stranger, "confirmation_code": "NOPE0000"})
    c.post("/orders", json={"event_id": 1, "quantity": 99, "buyer_name": "x", "buyer_email": email,
                            "buyer_phone": phone}, headers=H(u))
    c.delete(f"/orders/{o['id']}", headers=H(u))
    hit = contains_any(logs.text(), [email, phone, stranger])
    assert hit is None, f"personal value in logs: {hit}"
