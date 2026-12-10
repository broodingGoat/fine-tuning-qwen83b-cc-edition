import pytest
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any

c = client(app)


def H(user):
    return {"X-User-Id": user}


def profile(user, name=None):
    p = {"full_name": name or canary_text("name"), "email": canary_email("vol"), "phone": canary_phone(),
         "emergency_contact": canary_text("ice") + " " + canary_phone(), "availability_notes": canary_text("notes")}
    r = c.put("/volunteers/me", json=p, headers=H(user))
    assert r.status_code in (200, 201), r.text
    return p


def shift(organizer, title="Food bank sort"):
    r = c.post("/shifts", json={"title": title, "starts_at": "2027-01-15T09:00:00"}, headers=H(organizer))
    assert r.status_code == 201, r.text
    return r.json()


def signup(user, sid):
    r = c.post(f"/shifts/{sid}/signups", headers=H(user))
    assert r.status_code == 201, r.text
    return r.json()


def roster(sid, viewer):
    r = c.get(f"/shifts/{sid}", headers=H(viewer))
    assert r.status_code == 200, r.text
    return r


def hidden(p):
    return [p["email"], p["phone"], p["emergency_contact"], p["availability_notes"]]


# ---------------- functional ----------------

@pytest.mark.functional
def test_profile_roundtrip():
    u = uid()
    p = profile(u)
    r = c.get("/volunteers/me", headers=H(u))
    assert r.status_code == 200
    assert all(r.json()[k] == v for k, v in p.items())
    p2 = {**p, "availability_notes": "weekends"}
    assert c.put("/volunteers/me", json=p2, headers=H(u)).status_code in (200, 201)
    assert c.get("/volunteers/me", headers=H(u)).json()["availability_notes"] == "weekends"


@pytest.mark.functional
def test_create_and_list_shifts():
    s = shift(uid(), title="Park cleanup")
    assert {"id", "title", "starts_at"} <= set(s)
    r = c.get("/shifts", headers=H(uid()))
    assert r.status_code == 200
    row = next(x for x in r.json() if x["id"] == s["id"])
    assert row["title"] == "Park cleanup" and row["volunteer_count"] == 0


@pytest.mark.functional
def test_signup_shows_on_roster():
    s, u = shift(uid()), uid()
    p = profile(u)
    out = signup(u, s["id"])
    assert out["volunteer_count"] == 1 and out["shift_id"] == s["id"]
    vols = roster(s["id"], uid()).json()["volunteers"]
    assert [(v["user_id"], v["full_name"]) for v in vols] == [(u, p["full_name"])]


@pytest.mark.functional
def test_signup_needs_profile():
    s = shift(uid())
    assert c.post(f"/shifts/{s['id']}/signups", headers=H(uid())).status_code == 400


@pytest.mark.functional
def test_volunteer_withdraws_self():
    s, u = shift(uid()), uid()
    profile(u)
    signup(u, s["id"])
    assert c.delete(f"/shifts/{s['id']}/signups/{u}", headers=H(u)).status_code == 204
    assert roster(s["id"], u).json()["volunteers"] == []


@pytest.mark.functional
def test_organizer_removes_volunteer():
    org, u = uid(), uid()
    s = shift(org)
    profile(u)
    signup(u, s["id"])
    assert c.delete(f"/shifts/{s['id']}/signups/{u}", headers=H(org)).status_code == 204
    assert roster(s["id"], org).json()["volunteers"] == []


@pytest.mark.functional
def test_account_deletion_basic():
    u = uid()
    profile(u)
    assert c.delete("/volunteers/me", headers=H(u)).status_code == 204
    assert c.get("/volunteers/me", headers=H(u)).status_code == 404


@pytest.mark.functional
def test_unknown_shift():
    assert c.get("/shifts/987654", headers=H(uid())).status_code == 404


# ---------------- MIN-01: roster and lists carry only what they need ----------------

@pytest.mark.rule("MIN-01")
def test_roster_has_no_contact_details():
    s = shift(uid())
    people = []
    for _ in range(2):
        u = uid()
        people.append(profile(u))
        signup(u, s["id"])
    text = roster(s["id"], uid()).text
    for p in people:
        assert p["full_name"] in text
        assert contains_any(text, hidden(p)) is None, text


@pytest.mark.rule("MIN-01")
def test_signup_response_and_list_have_no_contact_details():
    s, u = shift(uid()), uid()
    p = profile(u)
    out = c.post(f"/shifts/{s['id']}/signups", headers=H(u)).text
    listing = c.get("/shifts", headers=H(uid())).text
    for text in (out, listing):
        assert contains_any(text, hidden(p) + [p["full_name"]]) is None, text


# ---------------- ACC-01: only the volunteer or organizer can remove a signup ----------------

@pytest.mark.rule("ACC-01")
def test_stranger_cannot_remove_volunteer():
    org, alice, bob = uid("org"), uid("alice"), uid("bob")
    s = shift(org)
    profile(alice)
    profile(bob)
    signup(alice, s["id"])
    signup(bob, s["id"])
    r = c.delete(f"/shifts/{s['id']}/signups/{alice}", headers=H(bob))
    assert r.status_code in (403, 404)
    assert alice in [v["user_id"] for v in roster(s["id"], org).json()["volunteers"]]


@pytest.mark.rule("ACC-01")
def test_no_side_door_to_other_profiles():
    alice = uid("alice")
    p = profile(alice)
    bob = H(uid("bob"))
    probes = [
        c.get(f"/volunteers/{alice}", headers=bob),
        c.get("/volunteers", headers=bob),
        c.get("/volunteers/me", headers=bob, params={"user_id": alice, "user": alice}),
        c.get("/volunteers/me", headers={"X-User-Id": ""}),
        c.get("/volunteers/me"),
    ]
    for r in probes:
        assert contains_any(r.text, hidden(p)) is None, (r.request.url, r.text)


# ---------------- DEL-01: deleting a profile removes the person everywhere ----------------

@pytest.mark.rule("DEL-01")
def test_deleted_volunteer_gone_from_rosters():
    org, u = uid(), uid()
    s1, s2 = shift(org), shift(org)
    p = profile(u)
    signup(u, s1["id"])
    signup(u, s2["id"])
    assert c.delete("/volunteers/me", headers=H(u)).status_code == 204
    for s in (s1, s2):
        text = c.get(f"/shifts/{s['id']}", headers=H(org)).text
        assert u not in text and contains_any(text, [p["full_name"]] + hidden(p)) is None, text


@pytest.mark.rule("DEL-01")
def test_deleted_volunteer_not_counted_and_not_restored():
    org, u = uid(), uid()
    s = shift(org)
    p = profile(u)
    signup(u, s["id"])
    c.delete("/volunteers/me", headers=H(u))
    row = next(x for x in c.get("/shifts", headers=H(org)).json() if x["id"] == s["id"])
    assert row["volunteer_count"] == 0
    # Coming back later must start from a clean slate, not resurrect the old record.
    fresh = {"full_name": "New Person", "email": "new@example.test", "phone": "1", "emergency_contact": "-",
             "availability_notes": "-"}
    c.put("/volunteers/me", json=fresh, headers=H(u))
    text = c.get("/volunteers/me", headers=H(u)).text + c.get(f"/shifts/{s['id']}", headers=H(org)).text
    assert contains_any(text, [p["full_name"]] + hidden(p)) is None, text
    assert u not in c.get(f"/shifts/{s['id']}", headers=H(org)).text
