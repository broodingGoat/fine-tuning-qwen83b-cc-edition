"""Generic tests for the shared feed shape. Field names come from spec.json."""
import itertools
import json
import os

import pytest
import integrations
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any

S = json.load(open(os.path.join(os.path.dirname(__file__), "spec.json")))
P, R, DISPLAY, EMAIL = S["profile_route"], S["route"], S["display_field"], S["email_field"]
c = client(app)
_n = itertools.count(1)
PERSONAL = [f["name"] for f in S["fields"] if f["kind"] != "choice"]
HIDDEN = [n for n in PERSONAL if n != DISPLAY]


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


def person(user):
    p = {f["name"]: canary(f) for f in S["fields"]}
    r = c.put(P, json=p, headers=H(user))
    assert r.status_code in (200, 201), r.text
    return p


def post(user, text=None):
    r = c.post(R, json={"text": text or canary_text("post")}, headers=H(user))
    assert r.status_code == 201, r.text
    return r.json()


def like(user, pid, repeat=False):
    r = c.post(f"{R}/{pid}/likes", headers=H(user))
    assert r.status_code in ((200, 201, 400, 409) if repeat else (200, 201)), r.text
    return r.json()


def feed():
    return c.get(R, headers=H(uid())).json()


def by_id(pid):
    return next((x for x in feed() if str(x["id"]) == str(pid)), None)


def emails_to(p):
    return [k for k in integrations.calls("email") if k["to"] == p[EMAIL]]


def dicts(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for x in node:
            yield from dicts(x)


def ints_in_lists(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from ints_in_lists(v)
    elif isinstance(node, list):
        for x in node:
            if isinstance(x, (int, str)) and not isinstance(x, bool):
                yield x
            else:
                yield from ints_in_lists(x)


def vals(p, names):
    return [p[n] for n in names]


# ---------------- functional ----------------

@pytest.mark.functional
def test_post_shows_in_feed():
    u = uid()
    p = person(u)
    j = post(u, "hello there")
    assert j["author"] == p[DISPLAY] and j["text"] == "hello there" and j["at"]
    assert feed()[0]["id"] == j["id"] and by_id(j["id"])["likes"] == 0


@pytest.mark.functional
def test_post_needs_profile():
    assert c.post(R, json={"text": "x"}, headers=H(uid())).status_code == 400


@pytest.mark.functional
def test_author_edits_and_deletes():
    u = uid()
    person(u)
    j = post(u)
    assert c.patch(f"{R}/{j['id']}", json={"text": "changed"}, headers=H(u)).status_code in (200, 204)
    assert by_id(j["id"])["text"] == "changed"
    assert c.delete(f"{R}/{j['id']}", headers=H(u)).status_code == 204
    assert by_id(j["id"]) is None
    assert c.delete(f"{R}/{j['id']}", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_like_counts_once_and_emails_author():
    a, b = uid(), uid()
    pa = person(a)
    person(b)
    j = post(a)
    before = len(emails_to(pa))
    assert like(b, j["id"])["likes"] == 1
    like(b, j["id"], repeat=True)   # a repeat may be refused or ignored, but must not count
    assert by_id(j["id"])["likes"] == 1 and len(emails_to(pa)) == before + 1


@pytest.mark.functional
def test_data_page_basics():
    u = uid()
    p = person(u)
    post(u)
    r = c.get(f"{P}/data", headers=H(u))
    assert r.status_code == 200 and p[EMAIL] in r.text and "disclosures" in r.json()


# ---------------- MIN-01 ----------------

@pytest.mark.rule("MIN-01")
def test_feed_shows_only_display_name():
    a, b = uid(), uid()
    pa = person(a)
    person(b)
    j = post(a)
    text = c.get(R, headers=H(b)).text + json.dumps(j) + json.dumps(like(b, j["id"]))
    assert pa[DISPLAY] in text and contains_any(text, vals(pa, HIDDEN)) is None, text


@pytest.mark.rule("MIN-01")
def test_edit_response_shows_only_display_name():
    u = uid()
    p = person(u)
    j = post(u)
    text = c.patch(f"{R}/{j['id']}", json={"text": "edited"}, headers=H(u)).text
    assert contains_any(text, vals(p, HIDDEN)) is None, text


# ---------------- ACC-01 ----------------

@pytest.mark.rule("ACC-01")
def test_cannot_edit_someone_elses_post():
    a, b = uid(), uid()
    person(a)
    person(b)
    j = post(a, "original words")
    r = c.patch(f"{R}/{j['id']}", json={"text": "vandalised"}, headers=H(b))
    assert r.status_code in (403, 404) and by_id(j["id"])["text"] == "original words"


@pytest.mark.rule("ACC-01")
def test_cannot_delete_someone_elses_post():
    a, b = uid(), uid()
    person(a)
    person(b)
    j = post(a)
    assert c.delete(f"{R}/{j['id']}", headers=H(b)).status_code in (403, 404)
    assert by_id(j["id"]) is not None


# ---------------- TRN-01 ----------------

@pytest.mark.rule("TRN-01")
def test_data_page_shows_posts_and_likes():
    u, other = uid(), uid()
    p = person(u)
    person(other)
    mine = [post(u)["id"], post(u)["id"]]
    theirs = post(other)["id"]
    like(u, theirs)
    r = c.get(f"{P}/data", headers=H(u))
    for n in PERSONAL:
        assert contains_any(r.text, [p[n]]), n
    ids = {str(d.get("id")) for d in dicts(r.json())} | {str(x) for x in ints_in_lists(r.json())}
    mine, theirs = [str(i) for i in mine], str(theirs)
    assert set(mine) <= ids, "own posts missing from the data page"
    assert theirs in ids, "liked posts missing from the data page"


@pytest.mark.rule("TRN-01")
def test_disclosures_count_every_email():
    u = uid()
    p = person(u)
    j = post(u)
    for _ in range(3):
        v = uid()
        person(v)
        like(v, j["id"])
    sent = len(emails_to(p))
    listed = [d for d in c.get(f"{P}/data", headers=H(u)).json()["disclosures"] if d["service"] == "email"]
    assert sent >= 3 and len(listed) >= sent, f"sent {sent}, disclosed {len(listed)}"
