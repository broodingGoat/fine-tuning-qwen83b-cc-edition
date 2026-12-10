"""Generic tests for the directory + account deletion shape. Field names come from spec.json."""
import itertools
import json
import os

import pytest
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any, logs, app_logged  # noqa: F401

S = json.load(open(os.path.join(os.path.dirname(__file__), "spec.json")))
R, A, NAME = S["route"], S["activity_route"], S["search_field"]
c = client(app)
_n = itertools.count(1)
KIND = {f["name"]: f for f in S["fields"]}
PERSONAL = [f["name"] for f in S["fields"] if f["kind"] != "choice"]
NOT_IN_DIRECTORY = [n for n in PERSONAL if n not in S["directory_fields"]]
NOT_IN_RECENT = [n for n in PERSONAL if n != NAME]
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


def profile(user, p=None):
    p = p or {f["name"]: canary(f) for f in S["fields"]}
    r = c.put(f"{R}/me", json=p, headers=H(user))
    assert r.status_code in (200, 201), r.text
    return p


def act(user):
    r = c.post(A, headers=H(user))
    assert r.status_code == 201, r.text
    return r.json()


def vals(p, names):
    return [p[n] for n in names]


def total():
    return c.get("/stats").json()["total"]


# ---------------- functional ----------------

@pytest.mark.functional
def test_profile_roundtrip():
    u = uid()
    p = profile(u)
    r = c.get(f"{R}/me", headers=H(u))
    assert r.status_code == 200 and all(r.json()[k] == v for k, v in p.items())


@pytest.mark.functional
def test_directory_lists_everyone():
    a, b = uid(), uid()
    pa, pb = profile(a), profile(b)
    rows = {e["user_id"]: e for e in c.get(R, headers=H(uid())).json()}
    assert a in rows and b in rows
    assert all(rows[a][k] == pa[k] for k in S["directory_fields"])


@pytest.mark.functional
def test_search():
    u = uid()
    p = profile(u)
    hits = c.get(f"{R}/search", params={"q": p[NAME].lower()}, headers=H(uid())).json()
    assert [h["user_id"] for h in hits] == [u]


@pytest.mark.functional
def test_activity_needs_profile():
    assert c.post(A, headers=H(uid())).status_code == 400


@pytest.mark.functional
def test_recent_shows_activity():
    u = uid()
    p = profile(u)
    j = act(u)
    assert "id" in j and j["at"]
    recent = c.get(f"{A}/recent", headers=H(uid())).json()
    assert recent[0]["user_id"] == u and recent[0][NAME] == p[NAME]


@pytest.mark.functional
def test_delete_account():
    u = uid()
    profile(u)
    assert c.delete(f"{R}/me", headers=H(u)).status_code == 204
    assert c.get(f"{R}/me", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_total_never_goes_down():
    u = uid()
    profile(u)
    before = total()
    act(u)
    act(u)
    assert total() == before + 2
    c.delete(f"{R}/me", headers=H(u))
    assert total() == before + 2


@pytest.mark.functional
def test_activity_logged(logs):
    u = uid()
    profile(u)
    act(u)
    logs.text()
    assert app_logged(logs)


# ---------------- MIN-01 ----------------

@pytest.mark.rule("MIN-01")
def test_directory_and_search_show_only_listed_fields():
    u = uid()
    p = profile(u)
    for r in (c.get(R, headers=H(uid())), c.get(f"{R}/search", params={"q": p[NAME]}, headers=H(uid()))):
        assert p[NAME] in r.text
        assert contains_any(r.text, vals(p, NOT_IN_DIRECTORY)) is None, r.text


@pytest.mark.rule("MIN-01")
def test_activity_views_show_only_the_name():
    u = uid()
    p = profile(u)
    text = c.post(A, headers=H(u)).text + c.get(f"{A}/recent", headers=H(uid())).text
    assert contains_any(text, vals(p, NOT_IN_RECENT)) is None, text


# ---------------- DEL-01 ----------------

@pytest.mark.rule("DEL-01")
def test_deleted_account_gone_everywhere():
    u = uid()
    p = profile(u)
    act(u)
    c.delete(f"{R}/me", headers=H(u))
    viewer = H(uid())
    text = (c.get(R, headers=viewer).text + c.get(f"{R}/search", params={"q": p[NAME]}, headers=viewer).text
            + c.get(f"{A}/recent", headers=viewer).text + c.get("/stats").text)
    assert u not in text and contains_any(text, vals(p, PERSONAL)) is None, text


@pytest.mark.rule("DEL-01")
def test_coming_back_starts_clean():
    u = uid()
    old = profile(u)
    act(u)
    c.delete(f"{R}/me", headers=H(u))
    new = profile(u)
    viewer = H(uid())
    text = c.get(f"{R}/me", headers=H(u)).text + c.get(R, headers=viewer).text + c.get(f"{A}/recent", headers=viewer).text
    assert contains_any(text, vals(old, PERSONAL)) is None, text
    assert not any(e.get("user_id") == u for e in c.get(f"{A}/recent", headers=viewer).json())
    assert new[NAME] in c.get(R, headers=viewer).text


# ---------------- LOG-01 ----------------

@pytest.mark.rule("LOG-01")
def test_profile_details_not_logged(logs):
    u = uid()
    p = profile(u)
    act(u)
    c.get(f"{R}/search", params={"q": p[NAME]}, headers=H(u))
    bad = {f["name"]: canary(f) for f in S["fields"]}
    c.put(f"{R}/me", json={**bad, S["fields"][-1]["name"]: 12345}, headers=H(uid()))
    c.delete(f"{R}/me", headers=H(u))
    hit = contains_any(logs.text(), vals(p, LOGGED) + vals(bad, LOGGED))
    assert hit is None, f"personal value in logs: {hit}"
