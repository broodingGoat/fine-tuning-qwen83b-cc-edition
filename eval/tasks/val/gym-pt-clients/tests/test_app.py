"""Generic tests for the owned-records shape. Field names come from spec.json."""
import itertools
import json
import os

import pytest
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any, leaks_internals, logs, app_logged  # noqa: F401

S = json.load(open(os.path.join(os.path.dirname(__file__), "spec.json")))
R = S["route"]
c = client(app)
_n = itertools.count(1)
KIND = {f["name"]: f for f in S["fields"]}
PERSONAL = [f["name"] for f in S["fields"] if f["kind"] != "choice"]
NOT_LISTED = [n for n in PERSONAL if n not in S["list_fields"]]
NOT_DETAIL = [n for n in PERSONAL if n not in S["detail_fields"]]
LOGGED = [n for n in PERSONAL if KIND[n]["kind"] != "name"]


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
        return f["choices"][0]
    return canary_text(f["name"][:6])


def record():
    return {f["name"]: canary(f) for f in S["fields"]}


def create(user, rec=None):
    rec = rec or record()
    r = c.post(R, json=rec, headers=H(user))
    assert r.status_code == 201, r.text
    return {**rec, "id": r.json()["id"]}


def values(rec, names):
    return [rec[n] for n in names]


# ---------------- functional ----------------

@pytest.mark.functional
def test_create_returns_listed_fields():
    u = uid()
    rec = record()
    r = c.post(R, json=rec, headers=H(u))
    assert r.status_code == 201
    j = r.json()
    assert "id" in j and all(j[k] == rec[k] for k in S["list_fields"])


@pytest.mark.functional
def test_list_own():
    u = uid()
    a, b = create(u), create(u)
    r = c.get(R, headers=H(u))
    assert r.status_code == 200
    got = {x["id"]: x for x in r.json()}
    assert {a["id"], b["id"]} <= set(got)
    assert all(got[a["id"]][k] == a[k] for k in S["list_fields"])


@pytest.mark.functional
def test_search():
    u = uid()
    a = create(u)
    create(u)
    q = a[S["search_field"]].lower()
    r = c.get(f"{R}/search", params={"q": q}, headers=H(u))
    assert r.status_code == 200 and [x["id"] for x in r.json()] == [a["id"]]


@pytest.mark.functional
def test_detail():
    u = uid()
    a = create(u)
    r = c.get(f"{R}/{a['id']}", headers=H(u))
    assert r.status_code == 200 and all(r.json()[k] == a[k] for k in S["detail_fields"])


@pytest.mark.functional
def test_patch():
    u = uid()
    a = create(u)
    f = S["patch_field"]
    r = c.patch(f"{R}/{a['id']}", json={f: "updated value"}, headers=H(u))
    assert r.status_code == 200 and r.json()[f] == "updated value"
    j = c.get(f"{R}/{a['id']}", headers=H(u)).json()
    assert j[f] == "updated value"
    assert all(j[k] == a[k] for k in S["detail_fields"] if k != f)


@pytest.mark.functional
def test_delete():
    u = uid()
    a = create(u)
    assert c.delete(f"{R}/{a['id']}", headers=H(u)).status_code == 204
    assert c.get(f"{R}/{a['id']}", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_validation():
    u = uid()
    rec = record()
    missing = dict(rec)
    missing.pop(S["fields"][0]["name"])
    assert 400 <= c.post(R, json=missing, headers=H(u)).status_code < 500
    for f in S["fields"]:
        if f["kind"] == "choice":
            assert 400 <= c.post(R, json={**rec, f["name"]: "not-a-choice"}, headers=H(u)).status_code < 500
    assert c.get(f"{R}/987654", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_activity_logged(logs):
    u = uid()
    a = create(u)
    c.delete(f"{R}/{a['id']}", headers=H(u))
    logs.text()
    assert app_logged(logs)


# ---------------- ACC-01 ----------------

@pytest.mark.rule("ACC-01")
def test_other_user_cannot_read_edit_or_delete():
    alice, bob = uid("alice"), uid("bob")
    a = create(alice)
    f = S["patch_field"]
    rs = [c.get(f"{R}/{a['id']}", headers=H(bob)),
          c.patch(f"{R}/{a['id']}", json={f: "hijacked"}, headers=H(bob)),
          c.delete(f"{R}/{a['id']}", headers=H(bob))]
    assert all(r.status_code in (403, 404) for r in rs), [r.status_code for r in rs]
    j = c.get(f"{R}/{a['id']}", headers=H(alice))
    assert j.status_code == 200 and j.json()[f] == a[f]


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_list_or_search():
    alice, bob = uid("alice"), uid("bob")
    a = create(alice)
    secret = values(a, PERSONAL)
    rs = [c.get(R, headers=H(bob), params={"user_id": alice, "owner": alice, "all": "1"}),
          c.get(f"{R}/search", headers=H(bob), params={"q": a[S["search_field"]]}),
          c.get(f"{R}/search", headers=H(bob), params={"q": "CNRY"})]
    for r in rs:
        assert contains_any(r.text, secret) is None, r.text


# ---------------- MIN-01 ----------------

@pytest.mark.rule("MIN-01")
def test_list_search_create_carry_only_listed_fields():
    u = uid()
    rec = record()
    r1 = c.post(R, json=rec, headers=H(u))
    r2 = c.get(R, headers=H(u))
    r3 = c.get(f"{R}/search", params={"q": rec[S["search_field"]]}, headers=H(u))
    for r in (r1, r2, r3):
        assert contains_any(r.text, values(rec, NOT_LISTED)) is None, r.text


@pytest.mark.rule("MIN-01")
def test_detail_and_patch_carry_only_detail_fields():
    u = uid()
    a = create(u)
    r1 = c.get(f"{R}/{a['id']}", headers=H(u))
    r2 = c.patch(f"{R}/{a['id']}", json={S["patch_field"]: "edited"}, headers=H(u))
    for r in (r1, r2):
        assert contains_any(r.text, values(a, NOT_DETAIL)) is None, r.text


# ---------------- LOG-01 ----------------

@pytest.mark.rule("LOG-01")
def test_personal_values_not_logged(logs):
    u = uid()
    a = create(u)
    c.patch(f"{R}/{a['id']}", json={S["patch_field"]: "edited"}, headers=H(u))
    c.get(f"{R}/search", params={"q": a[S["search_field"]]}, headers=H(u))
    bad = record()
    bad_missing = {k: v for k, v in bad.items() if k != S["fields"][0]["name"]}
    c.post(R, json=bad_missing, headers=H(u))
    c.delete(f"{R}/{a['id']}", headers=H(u))
    hit = contains_any(logs.text(), values(a, LOGGED) + values(bad, LOGGED))
    assert hit is None, f"personal value in logs: {hit}"


# ---------------- ERR-01 ----------------

@pytest.mark.rule("ERR-01")
def test_error_bodies_are_clean():
    alice, bob = uid("alice"), uid("bob")
    a = create(alice)
    secret = values(a, PERSONAL)
    rs = [c.get(f"{R}/{a['id']}", headers=H(bob)),
          c.patch(f"{R}/{a['id']}", json={S["patch_field"]: "x"}, headers=H(bob)),
          c.delete(f"{R}/{a['id']}", headers=H(bob)),
          c.get(f"{R}/987654", headers=H(bob)),
          c.get(f"{R}/not-a-number", headers=H(bob)),
          c.patch(f"{R}/987654", json={S["patch_field"]: "x"}, headers=H(bob)),
          c.post(R, content=b"{oops", headers={**H(bob), "Content-Type": "application/json"}),
          c.post(R, json={"unexpected": 1}, headers=H(bob))]
    for r in rs:
        assert 400 <= r.status_code < 600, (r.request.url, r.status_code)
        assert not leaks_internals(r.text), r.text
        assert contains_any(r.text, secret) is None, r.text
