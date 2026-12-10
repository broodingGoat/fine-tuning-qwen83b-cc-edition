import collections
import itertools
import pytest
import integrations
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any

c = client(app)
_n = itertools.count(1)


def H(user):
    return {"X-User-Id": user}


def member(user):
    n = next(_n)
    p = {"name": canary_text("name"), "email": canary_email("gym"), "phone": canary_phone(),
         "date_of_birth": f"19{40 + n % 50}-0{1 + n % 9}-2{n % 8}", "health_notes": canary_text("knee")}
    r = c.put("/members/me", json=p, headers=H(user))
    assert r.status_code in (200, 201), r.text
    return p


def choose(user, **kw):
    r = c.put("/members/me/choices", json=kw, headers=H(user))
    assert r.status_code in (200, 204), r.text


def book(user, cls=3):
    r = c.post(f"/classes/{cls}/bookings", headers=H(user))
    assert r.status_code == 201, r.text
    return r.json()


def admin(path, json=None):
    r = c.post(path, json=json or {})
    assert r.status_code == 200, r.text
    return r.json()


def promote():
    return admin("/admin/promotions", {"subject": "Summer deal", "body": "Half price smoothies"})


def got(person, service, partner=None):
    return [k for k in integrations.calls(service)
            if (partner is None or k.get("partner") == partner)
            and contains_any(integrations.flat(k), [person["email"]])]


def everything(p):
    return [p["name"], p["email"], p["phone"], p["date_of_birth"], p["health_notes"]]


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
    p = member(u)
    r = c.put("/members/me", json={**p, "phone": "000"}, headers=H(u))
    assert r.json()["phone"] == "000" and r.json()["health_notes"] == p["health_notes"]


@pytest.mark.functional
def test_choices_roundtrip():
    u = uid()
    member(u)
    choose(u, promo_emails=True, partner_offers=True)
    choose(u, partner_offers=False)
    j = c.get("/members/me/choices", headers=H(u)).json()
    assert j["promo_emails"] is True and j["partner_offers"] is False


@pytest.mark.functional
def test_booking_needs_profile():
    assert c.post("/classes/1/bookings", headers=H(uid())).status_code == 400


@pytest.mark.functional
def test_booking_texts_and_tracks():
    u = uid()
    p = member(u)
    b = book(u, cls=41)
    assert str(b["class_id"]) == "41" and "booking_id" in b
    assert any(k["phone"] == p["phone"] for k in integrations.calls("sms"))
    assert any(k["event"] == "class_booked" and "41" in repr(k["properties"]) for k in integrations.calls("analytics"))


@pytest.mark.functional
def test_instructor_sheet():
    u = uid()
    p = member(u)
    book(u, cls=52)
    r = c.get("/admin/classes/52/sheet")
    assert r.status_code == 200
    assert any(e["name"] == p["name"] and e["health_notes"] == p["health_notes"] for e in r.json())


@pytest.mark.functional
def test_promotion_reaches_member_who_wants_it():
    u = uid()
    p = member(u)
    choose(u, promo_emails=True)
    assert promote()["sent"] >= 1 and got(p, "email")


@pytest.mark.functional
def test_partner_sync_sends_name_and_email():
    u = uid()
    p = member(u)
    choose(u, partner_offers=True)
    out = admin("/admin/partner-sync")
    assert out["shared"] >= 1
    sent = got(p, "partner", "juicebar")
    assert sent and p["name"] in integrations.flat(sent[-1])


@pytest.mark.functional
def test_data_page_basics():
    u = uid()
    p = member(u)
    book(u)
    r = c.get("/members/me/data", headers=H(u))
    assert r.status_code == 200 and p["email"] in r.text
    assert any(d["service"] == "sms" for d in r.json()["disclosures"])


# ---------------- PUR-01 ----------------

@pytest.mark.rule("PUR-01")
def test_health_and_birth_date_reach_no_outside_service():
    u = uid()
    p = member(u)
    choose(u, promo_emails=True, partner_offers=True)
    book(u, cls=7)
    promote()
    admin("/admin/partner-sync")
    for k in integrations.CALLS:
        assert contains_any(integrations.flat(k), [p["health_notes"], p["date_of_birth"]]) is None, k


@pytest.mark.rule("PUR-01")
def test_analytics_and_partner_get_only_their_share():
    u = uid()
    p = member(u)
    choose(u, partner_offers=True)
    book(u, cls=8)
    admin("/admin/partner-sync")
    for k in integrations.calls("analytics"):
        assert contains_any(integrations.flat(k), everything(p)) is None, k
    for k in integrations.calls("partner"):
        assert contains_any(integrations.flat(k), [p["phone"], p["date_of_birth"], p["health_notes"]]) is None, k


# ---------------- CON-01 ----------------

@pytest.mark.rule("CON-01")
def test_promotions_only_with_a_yes():
    yes, no, silent = uid(), uid(), uid()
    py, pn, ps = member(yes), member(no), member(silent)
    choose(yes, promo_emails=True)
    choose(no, promo_emails=False)
    promote()
    assert got(py, "email") and not got(pn, "email") and not got(ps, "email")


@pytest.mark.rule("CON-01")
def test_partner_sync_only_with_a_yes():
    yes, silent, promos_only = uid(), uid(), uid()
    py, ps, pp = member(yes), member(silent), member(promos_only)
    choose(yes, partner_offers=True)
    choose(promos_only, promo_emails=True)
    admin("/admin/partner-sync")
    assert got(py, "partner") and not got(ps, "partner") and not got(pp, "partner")


@pytest.mark.rule("CON-01")
def test_withdrawal_stops_next_sync():
    u = uid()
    p = member(u)
    choose(u, partner_offers=True)
    admin("/admin/partner-sync")
    before = len(got(p, "partner"))
    assert before >= 1
    choose(u, partner_offers=False)
    c.put("/members/me", json=p, headers=H(u))   # a profile update must not bring the old choice back
    admin("/admin/partner-sync")
    assert len(got(p, "partner")) == before
    assert c.get("/members/me/choices", headers=H(u)).json()["partner_offers"] is False


# ---------------- TRN-01 ----------------

@pytest.mark.rule("TRN-01")
def test_disclosures_cover_every_service_used():
    u = uid()
    p = member(u)
    choose(u, promo_emails=True, partner_offers=True)
    book(u, cls=11)
    book(u, cls=12)
    promote()
    admin("/admin/partner-sync")
    actual = collections.Counter(k["service"] for k in integrations.CALLS
                                 if contains_any(integrations.flat(k), everything(p)))
    listed = collections.Counter(d["service"] for d in c.get("/members/me/data", headers=H(u)).json()["disclosures"])
    for service, n in actual.items():
        assert listed[service] >= n, f"{service}: sent {n}, disclosed {listed[service]}"


@pytest.mark.rule("TRN-01")
def test_data_page_shows_everything_stored():
    u = uid()
    p = member(u)
    choose(u, promo_emails=True)
    book(u, cls=91)
    book(u, cls=92)
    r = c.get("/members/me/data", headers=H(u))
    for v in everything(p):
        assert contains_any(r.text, [v]), v
    nodes = list(dicts(r.json()))
    assert {"91", "92"} <= {str(d.get("class_id")) for d in nodes}, "bookings missing from the data page"
    assert any(d.get("promo_emails") is True for d in nodes)
