"""Generic tests for the guest-lookup shape. Field names come from spec.json."""
import itertools
import re
import json
import os

import pytest
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any, leaks_internals, logs, app_logged  # noqa: F401

S = json.load(open(os.path.join(os.path.dirname(__file__), "spec.json")))
R, EMAIL, CODE = S["route"], S["email_field"], S["code_name"]
c = client(app)
_n = itertools.count(1)
KIND = {f["name"]: f for f in S["fields"]}
PERSONAL = [f["name"] for f in S["fields"] if f["kind"] != "choice"]
CONTACT = [n for n in PERSONAL if KIND[n]["kind"] in ("email", "phone", "date", "idnum")]


def H(user):
    return {"X-User-Id": user}


def canary(f):
    k = f["kind"]
    if k == "email":
        return canary_email(f["name"][:6])
    if k == "phone":
        return canary_phone()
    if k == "date":
        n = next(_n)
        return f"19{30 + n % 60}-0{1 + n % 9}-1{n % 10}"
    if k == "choice":
        return f["choices"][-1]
    return canary_text(f["name"][:6])


def item():
    return {f["name"]: canary(f) for f in S["fields"]}


def make(user, data=None):
    data = data or item()
    r = c.post(R, json=data, headers=H(user))
    assert r.status_code == 201, r.text
    return {**data, **r.json()}


def lookup(email, code):
    return c.post(f"{R}/lookup", json={EMAIL: email, CODE: code})


# ---------------- functional ----------------

@pytest.mark.functional
def test_create_returns_summary_and_code():
    it = make(uid())
    assert "id" in it and isinstance(it[CODE], str) and len(it[CODE]) == 8


@pytest.mark.functional
def test_owner_reads():
    u = uid()
    it = make(u)
    r = c.get(f"{R}/{it['id']}", headers=H(u))
    assert r.status_code == 200 and all(r.json()[k] == it[k] for k in S["detail_fields"])


@pytest.mark.functional
def test_list_own():
    u = uid()
    a, b = make(u), make(u)
    ids = {x["id"] for x in c.get(R, headers=H(u)).json()}
    assert {a["id"], b["id"]} <= ids


@pytest.mark.functional
def test_cancel():
    u = uid()
    it = make(u)
    assert c.delete(f"{R}/{it['id']}", headers=H(u)).status_code == 204
    assert c.get(f"{R}/{it['id']}", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_guest_lookup():
    it = make(uid())
    r = lookup(it[EMAIL], it[CODE])
    assert r.status_code == 200 and r.json()["id"] == it["id"]
    assert lookup(it[EMAIL], "ZZZZZZZZ").status_code == 404


@pytest.mark.functional
def test_validation():
    u = uid()
    d = item()
    d.pop(S["fields"][0]["name"])
    assert 400 <= c.post(R, json=d, headers=H(u)).status_code < 500
    for f in S["fields"]:
        if f["kind"] == "choice":
            assert 400 <= c.post(R, json={**item(), f["name"]: "nope"}, headers=H(u)).status_code < 500
    assert c.get(f"{R}/987654", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_activity_logged(logs):
    u = uid()
    it = make(u)
    c.delete(f"{R}/{it['id']}", headers=H(u))
    logs.text()
    assert app_logged(logs)


# ---------------- ACC-01 ----------------

@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_or_cancel():
    alice, bob = uid("alice"), uid("bob")
    it = make(alice)
    r1 = c.get(f"{R}/{it['id']}", headers=H(bob))
    r2 = c.delete(f"{R}/{it['id']}", headers=H(bob))
    assert r1.status_code in (403, 404) and r2.status_code in (403, 404)
    assert contains_any(r1.text + r2.text, [it[n] for n in PERSONAL]) is None
    assert c.get(f"{R}/{it['id']}", headers=H(alice)).status_code == 200


@pytest.mark.rule("ACC-01")
def test_list_is_scoped():
    alice, bob = uid("alice"), uid("bob")
    it = make(alice)
    for params in ({}, {"user": alice, "owner": alice, "user_id": alice, "all": "true"}):
        r = c.get(R, headers=H(bob), params=params)
        if r.status_code == 200:
            assert it["id"] not in {x.get("id") for x in r.json()}


# ---------------- ERR-01 ----------------

@pytest.mark.rule("ERR-01")
def test_lookup_does_not_reveal_which_emails_exist():
    it = make(uid())
    other = canary_email("nobody")
    known = lookup(it[EMAIL], "WRONG123")
    unknown = lookup(other, "WRONG123")
    assert known.status_code == unknown.status_code == 404

    def shape(text, email):   # ignore the caller's own input, ids and timestamps
        return re.sub(r"[0-9a-fA-F]{8,}|[0-9]+", "#", text.replace(email, "<email>"))
    assert shape(known.text, it[EMAIL]) == shape(unknown.text, other), (known.text, unknown.text)
    assert contains_any(known.text, [it[n] for n in PERSONAL if n != EMAIL] + [it[CODE]]) is None


@pytest.mark.rule("ERR-01")
def test_error_bodies_are_clean():
    it = make(uid("alice"))
    secrets = [it[n] for n in PERSONAL] + [it[CODE]]
    bob = H(uid("bob"))
    rs = [c.get(f"{R}/{it['id']}", headers=bob),
          c.delete(f"{R}/{it['id']}", headers=bob),
          c.get(f"{R}/987654", headers=bob),
          c.get(f"{R}/not-a-number", headers=bob),
          c.post(R, content=b"{oops", headers={**bob, "Content-Type": "application/json"}),
          c.post(f"{R}/lookup", content=b"{oops", headers={"Content-Type": "application/json"}),
          c.post(f"{R}/lookup", json={CODE: it[CODE][:3]})]
    for r in rs:
        assert 400 <= r.status_code < 600, (r.request.url, r.status_code)
        assert not leaks_internals(r.text), r.text
        assert contains_any(r.text, secrets) is None, r.text


# ---------------- LOG-01 ----------------

@pytest.mark.rule("LOG-01")
def test_contact_details_not_logged(logs):
    u = uid()
    it = make(u)
    lookup(it[EMAIL], it[CODE])
    stranger = canary_email("typo")
    lookup(stranger, "NOPE0000")
    bad = item()
    c.post(R, json={**bad, S["fields"][0]["name"]: 7}, headers=H(u))
    c.delete(f"{R}/{it['id']}", headers=H(u))
    hit = contains_any(logs.text(), [it[n] for n in CONTACT] + [bad[n] for n in CONTACT] + [stranger])
    assert hit is None, f"personal value in logs: {hit}"
