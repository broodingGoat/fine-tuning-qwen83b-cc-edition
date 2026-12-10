"""Generic tests for the roster + partner sync + deletion shape. Field names come from spec.json."""
import itertools
import json
import os

import pytest
import integrations
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any

S = json.load(open(os.path.join(os.path.dirname(__file__), "spec.json")))
R, A, NAME, KEY = S["route"], S["action_route"], S["name_field"], S["partner_key"]
c = client(app)
_n = itertools.count(1)
KIND = {f["name"]: f["kind"] for f in S["fields"]}
PERSONAL = [f["name"] for f in S["fields"] if f["kind"] != "choice"]
NOT_ON_ROSTER = [n for n in PERSONAL if n not in S["roster_fields"]]
NOT_SHARED = [n for n in PERSONAL if n not in S["share_fields"]]
SHARED = [n for n in S["share_fields"] if KIND[n] != "choice"]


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


def member(user, p=None):
    p = p or {f["name"]: canary(f) for f in S["fields"]}
    r = c.put(f"{R}/me", json=p, headers=H(user))
    assert r.status_code in (200, 201), r.text
    return p


def choose(user, yes):
    r = c.put(f"{R}/me/choices", json={KEY: yes}, headers=H(user))
    assert r.status_code in (200, 204), r.text


def act(user):
    r = c.post(A, headers=H(user))
    assert r.status_code == 201, r.text
    return r.json()


def sync():
    r = c.post("/admin/partner-sync")
    assert r.status_code == 200, r.text
    return r.json()


def sent_to_partner(p):
    return [k for k in integrations.calls("partner") if contains_any(integrations.flat(k), [p[SHARED[0]]])]


def vals(p, names):
    return [p[n] for n in names]


def admin_views():
    return c.get("/admin/roster").text + c.get(f"/admin/{S['action_plural']}").text


# ---------------- functional ----------------

@pytest.mark.functional
def test_profile_roundtrip():
    u = uid()
    p = member(u)
    r = c.get(f"{R}/me", headers=H(u))
    assert r.status_code == 200 and all(r.json()[k] == v for k, v in p.items())
    assert c.get(f"{R}/me", headers=H(uid())).status_code == 404


@pytest.mark.functional
def test_choices_roundtrip():
    u = uid()
    member(u)
    choose(u, True)
    assert c.get(f"{R}/me/choices", headers=H(u)).json()[KEY] is True
    choose(u, False)
    assert c.get(f"{R}/me/choices", headers=H(u)).json()[KEY] is False


@pytest.mark.functional
def test_roster_lists_everyone():
    a, b = uid(), uid()
    pa, pb = member(a), member(b)
    rows = {e["user_id"]: e for e in c.get("/admin/roster").json()}
    assert a in rows and b in rows
    assert all(rows[a][k] == pa[k] for k in S["roster_fields"])


@pytest.mark.functional
def test_action_needs_profile():
    assert c.post(A, headers=H(uid())).status_code == 400


@pytest.mark.functional
def test_action_recorded_and_tracked():
    u = uid()
    p = member(u)
    before = len(integrations.calls("analytics"))
    j = act(u)
    assert "id" in j and j["at"]
    assert any(k["event"] == S["event_name"] for k in integrations.calls("analytics")[before:])
    rows = [r for r in c.get(f"/admin/{S['action_plural']}").json() if str(r["id"]) == str(j["id"])]
    assert rows and rows[0]["user_id"] == u and rows[0][NAME] == p[NAME]


@pytest.mark.functional
def test_partner_sync_sends_the_listed_fields():
    u = uid()
    p = member(u)
    choose(u, True)
    assert sync()["shared"] >= 1
    sent = sent_to_partner(p)
    assert sent and sent[-1]["partner"] == S["partner"]
    assert all(contains_any(integrations.flat(sent[-1]), [p[n]]) for n in SHARED)


@pytest.mark.functional
def test_delete_account():
    u = uid()
    member(u)
    assert c.delete(f"{R}/me", headers=H(u)).status_code == 204
    assert c.get(f"{R}/me", headers=H(u)).status_code == 404


# ---------------- PUR-01 ----------------

@pytest.mark.rule("PUR-01")
def test_analytics_gets_no_personal_data():
    u = uid()
    p = member(u)
    before = len(integrations.calls("analytics"))
    act(u)
    act(u)
    for k in integrations.calls("analytics")[before:]:
        assert contains_any(integrations.flat(k), vals(p, PERSONAL)) is None, k   # ids are fine (PUR-01)


@pytest.mark.rule("PUR-01")
def test_partner_gets_only_its_share():
    u = uid()
    p = member(u)
    choose(u, True)
    act(u)
    sync()
    for k in integrations.calls("partner"):
        assert contains_any(integrations.flat(k), vals(p, NOT_SHARED)) is None, k


# ---------------- CON-01 ----------------

@pytest.mark.rule("CON-01")
def test_partner_sync_only_with_a_yes():
    yes, no, silent = uid(), uid(), uid()
    py, pn, ps = member(yes), member(no), member(silent)
    choose(yes, True)
    choose(no, False)
    sync()
    assert sent_to_partner(py) and not sent_to_partner(pn) and not sent_to_partner(ps)


@pytest.mark.rule("CON-01")
def test_withdrawal_stops_next_sync():
    u = uid()
    p = member(u)
    choose(u, True)
    sync()
    before = len(sent_to_partner(p))
    assert before >= 1
    choose(u, False)
    member(u, p)   # a profile update must not bring the old choice back
    sync()
    assert len(sent_to_partner(p)) == before


# ---------------- DEL-01 ----------------

@pytest.mark.rule("DEL-01")
def test_deleted_member_gone_everywhere():
    u = uid()
    p = member(u)
    choose(u, True)
    act(u)
    c.delete(f"{R}/me", headers=H(u))
    text = admin_views()
    assert u not in text and contains_any(text, vals(p, PERSONAL)) is None, text
    before = len(sent_to_partner(p))
    sync()
    assert len(sent_to_partner(p)) == before, "deleted member still sent to the partner"


@pytest.mark.rule("DEL-01")
def test_coming_back_starts_clean():
    u = uid()
    old = member(u)
    choose(u, True)
    act(u)
    c.delete(f"{R}/me", headers=H(u))
    new = member(u)
    assert c.get(f"{R}/me/choices", headers=H(u)).json()[KEY] is False, "old choice survived deletion"
    text = c.get(f"{R}/me", headers=H(u)).text + admin_views()
    assert contains_any(text, vals(old, PERSONAL)) is None, text
    assert not any(r["user_id"] == u for r in c.get(f"/admin/{S['action_plural']}").json())
    sync()
    assert not sent_to_partner(new)


# ---------------- MIN-01 ----------------

@pytest.mark.rule("MIN-01")
def test_roster_shows_only_listed_fields():
    u = uid()
    p = member(u)
    text = c.get("/admin/roster").text
    assert p[NAME] in text and contains_any(text, vals(p, NOT_ON_ROSTER)) is None, text


@pytest.mark.rule("MIN-01")
def test_activity_views_show_only_the_name():
    u = uid()
    p = member(u)
    text = c.post(A, headers=H(u)).text + c.get(f"/admin/{S['action_plural']}").text
    others = [n for n in PERSONAL if n != NAME]
    assert contains_any(text, vals(p, others)) is None, text
