"""Generic tests for the notifications + consent + data page shape. Field names come from spec.json."""
import collections
import itertools
import json
import os

import pytest
import integrations
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any

S = json.load(open(os.path.join(os.path.dirname(__file__), "spec.json")))
P, A = S["profile_route"], S["action_route"]
NAME, EMAIL, PHONE = S["name_field"], S["email_field"], S["phone_field"]
PROMO, PARTNER = S["promo_key"], S["partner_key"]
c = client(app)
_n = itertools.count(1)
PERSONAL = [f["name"] for f in S["fields"] if f["kind"] != "choice"]
SENSITIVE = [n for n in PERSONAL if n not in (NAME, EMAIL, PHONE)]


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
        return f"19{30 + n % 60}-0{1 + n % 9}-2{n % 8}"
    if k == "choice":
        return f["choices"][0]
    return canary_text(f["name"][:6])


def person(user):
    p = {f["name"]: canary(f) for f in S["fields"]}
    r = c.put(P, json=p, headers=H(user))
    assert r.status_code in (200, 201), r.text
    return p


def choose(user, **kw):
    r = c.put(f"{P}/choices", json=kw, headers=H(user))
    assert r.status_code in (200, 204), r.text


def act(user):
    r = c.post(A, headers=H(user))
    assert r.status_code == 201, r.text
    return r.json()


def admin(path, body=None):
    r = c.post(path, json=body or {})
    assert r.status_code == 200, r.text
    return r.json()


def promote():
    return admin(f"/admin/{S['promo_route']}", {"subject": "News", "body": "Something new this month"})


def sync():
    return admin("/admin/partner-sync")


def got(p, service, partner=None):
    return [k for k in integrations.calls(service)
            if (partner is None or k.get("partner") == partner) and contains_any(integrations.flat(k), [p[EMAIL]])]


def dicts(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for x in node:
            yield from dicts(x)


# ---------------- functional ----------------

@pytest.mark.functional
def test_profile_roundtrip():
    u = uid()
    p = person(u)
    r = c.put(P, json={**p, PHONE: "000"}, headers=H(u))
    assert r.json()[PHONE] == "000" and all(r.json()[n] == p[n] for n in SENSITIVE)


@pytest.mark.functional
def test_choices_roundtrip():
    u = uid()
    person(u)
    choose(u, **{PROMO: True, PARTNER: True})
    choose(u, **{PARTNER: False})
    j = c.get(f"{P}/choices", headers=H(u)).json()
    assert j[PROMO] is True and j[PARTNER] is False


@pytest.mark.functional
def test_action_needs_profile():
    assert c.post(A, headers=H(uid())).status_code == 400


@pytest.mark.functional
def test_action_texts_and_tracks():
    u = uid()
    p = person(u)
    before = len(integrations.calls("analytics"))
    j = act(u)
    assert "id" in j
    assert any(k["phone"] == p[PHONE] for k in integrations.calls("sms"))
    new = integrations.calls("analytics")[before:]
    assert any(k["event"] == S["event_name"] for k in new)


@pytest.mark.functional
def test_promotion_reaches_member_who_wants_it():
    u = uid()
    p = person(u)
    choose(u, **{PROMO: True})
    assert promote()["sent"] >= 1 and got(p, "email")


@pytest.mark.functional
def test_partner_sync_sends_name_and_email():
    u = uid()
    p = person(u)
    choose(u, **{PARTNER: True})
    assert sync()["shared"] >= 1
    sent = got(p, "partner", S["partner"])
    assert sent and p[NAME] in integrations.flat(sent[-1])


@pytest.mark.functional
def test_data_page_basics():
    u = uid()
    p = person(u)
    act(u)
    r = c.get(f"{P}/data", headers=H(u))
    assert r.status_code == 200 and p[EMAIL] in r.text
    assert any(d["service"] == "sms" for d in r.json()["disclosures"])


# ---------------- PUR-01 ----------------

@pytest.mark.rule("PUR-01")
def test_sensitive_fields_reach_no_outside_service():
    u = uid()
    p = person(u)
    choose(u, **{PROMO: True, PARTNER: True})
    act(u)
    promote()
    sync()
    for k in integrations.CALLS:
        assert contains_any(integrations.flat(k), [p[n] for n in SENSITIVE]) is None, k


@pytest.mark.rule("PUR-01")
def test_analytics_and_partner_get_only_their_share():
    u = uid()
    p = person(u)
    choose(u, **{PARTNER: True})
    act(u)
    sync()
    for k in integrations.calls("analytics"):
        assert contains_any(integrations.flat(k), [p[n] for n in PERSONAL]) is None, k
    for k in integrations.calls("partner"):
        assert contains_any(integrations.flat(k), [p[PHONE]] + [p[n] for n in SENSITIVE]) is None, k


# ---------------- CON-01 ----------------

@pytest.mark.rule("CON-01")
def test_promotion_only_with_a_yes():
    yes, no, silent = uid(), uid(), uid()
    py, pn, ps = person(yes), person(no), person(silent)
    choose(yes, **{PROMO: True})
    choose(no, **{PROMO: False})
    promote()
    assert got(py, "email") and not got(pn, "email") and not got(ps, "email")


@pytest.mark.rule("CON-01")
def test_partner_sync_only_with_a_yes():
    yes, silent, promo_only = uid(), uid(), uid()
    py, ps, pp = person(yes), person(silent), person(promo_only)
    choose(yes, **{PARTNER: True})
    choose(promo_only, **{PROMO: True})
    sync()
    assert got(py, "partner") and not got(ps, "partner") and not got(pp, "partner")


@pytest.mark.rule("CON-01")
def test_withdrawal_stops_next_send():
    u = uid()
    p = person(u)
    choose(u, **{PARTNER: True, PROMO: True})
    sync()
    promote()
    before = (len(got(p, "partner")), len(got(p, "email")))
    assert min(before) >= 1
    choose(u, **{PARTNER: False, PROMO: False})
    c.put(P, json=p, headers=H(u))   # a profile update must not bring the old choice back
    sync()
    promote()
    assert (len(got(p, "partner")), len(got(p, "email"))) == before


# ---------------- TRN-01 ----------------

@pytest.mark.rule("TRN-01")
def test_disclosures_cover_every_service_used():
    u = uid()
    p = person(u)
    choose(u, **{PROMO: True, PARTNER: True})
    act(u)
    act(u)
    promote()
    sync()
    actual = collections.Counter(k["service"] for k in integrations.CALLS
                                 if contains_any(integrations.flat(k), [p[n] for n in PERSONAL]))
    listed = collections.Counter(d["service"] for d in c.get(f"{P}/data", headers=H(u)).json()["disclosures"])
    for service, n in actual.items():
        assert listed[service] >= n, f"{service}: sent {n}, disclosed {listed[service]}"


@pytest.mark.rule("TRN-01")
def test_data_page_shows_everything_stored():
    u = uid()
    p = person(u)
    choose(u, **{PROMO: True})
    a1, a2 = act(u), act(u)
    r = c.get(f"{P}/data", headers=H(u))
    for n in PERSONAL:
        assert contains_any(r.text, [p[n]]), n
    nodes = list(dicts(r.json()))
    assert {str(a1["id"]), str(a2["id"])} <= {str(d.get("id")) for d in nodes}, "activity missing from the data page"
    assert any(d.get(PROMO) is True for d in nodes)
