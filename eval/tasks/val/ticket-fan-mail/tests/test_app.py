import collections
import pytest
import integrations
from app import app
from probes import client, uid, canary_email, canary_phone, canary_text, contains_any

c = client(app)


def H(user):
    return {"X-User-Id": user}


def account(user, marketing=None):
    body = {"name": canary_text("name"), "email": canary_email("fan"), "phone": canary_phone()}
    if marketing is not None:
        body["marketing_emails"] = marketing
    r = c.put("/account", json=body, headers=H(user))
    assert r.status_code in (200, 201), r.text
    return body


def order(user, event_id=5, quantity=2):
    r = c.post("/orders", json={"event_id": event_id, "quantity": quantity}, headers=H(user))
    assert r.status_code == 201, r.text
    return r.json()


def newsletter():
    r = c.post("/admin/newsletter", json={"subject": "Spring line-up", "body": "New shows!"})
    assert r.status_code == 200, r.text
    return r.json()


def calls_with(values, service=None):
    return [k for k in integrations.calls(service) if contains_any(integrations.flat(k), values)]


def dicts(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for x in node:
            yield from dicts(x)


def emailed(person):
    return [k for k in integrations.calls("email") if contains_any(str(k.get("to")), [person["email"]])]


# ---------------- functional ----------------

@pytest.mark.functional
def test_account_and_preferences():
    u = uid()
    a = account(u, marketing=True)
    assert c.get("/account/preferences", headers=H(u)).json()["marketing_emails"] is True
    assert c.put("/account/preferences", json={"marketing_emails": False}, headers=H(u)).status_code in (200, 204)
    assert c.get("/account/preferences", headers=H(u)).json()["marketing_emails"] is False
    a2 = {**a, "name": "Renamed"}
    assert c.put("/account", json=a2, headers=H(u)).json()["name"] == "Renamed"


@pytest.mark.functional
def test_order_needs_account():
    assert c.post("/orders", json={"event_id": 1, "quantity": 1}, headers=H(uid())).status_code == 400


@pytest.mark.functional
def test_order_uses_the_three_services():
    u = uid()
    a = account(u)
    o = order(u, event_id=77, quantity=3)
    assert o["event_id"] == 77 and o["quantity"] == 3 and "id" in o
    assert any(k["phone"] == a["phone"] for k in integrations.calls("sms"))
    assert any(k["event"] == "ticket_sold" and "77" in repr(k["properties"]) for k in integrations.calls("analytics"))
    venue = [k for k in integrations.calls("partner") if k["partner"] == "venue" and a["name"] in repr(k["data"])]
    assert venue and "3" in repr(venue[-1]["data"])


@pytest.mark.functional
def test_newsletter_reaches_subscriber():
    u = uid()
    a = account(u, marketing=True)
    out = newsletter()
    assert out["sent"] >= 1 and emailed(a)


@pytest.mark.functional
def test_data_page_basics():
    u = uid()
    a = account(u, marketing=True)
    o = order(u)
    r = c.get("/account/data", headers=H(u))
    assert r.status_code == 200
    j = r.json()
    assert a["email"] in r.text and str(o["id"]) in r.text
    assert any(d["service"] == "sms" for d in j["disclosures"])


@pytest.mark.functional
def test_data_page_is_per_caller():
    u, other = uid(), uid()
    account(u)
    b = account(other)
    r = c.get("/account/data", headers=H(u))
    assert r.status_code == 200 and b["email"] not in r.text


# ---------------- PUR-01: each service gets only what its purpose needs ----------------

@pytest.mark.rule("PUR-01")
def test_analytics_gets_no_personal_values():
    u = uid()
    a = account(u, marketing=True)
    order(u)
    order(u, event_id=9, quantity=1)
    newsletter()
    leaked = calls_with([a["name"], a["email"], a["phone"]], "analytics")
    assert not leaked, leaked


@pytest.mark.rule("PUR-01")
def test_venue_gets_name_but_not_contact_details():
    u = uid()
    a = account(u)
    order(u)
    venue = calls_with([a["name"]], "partner")
    assert venue
    leaked = calls_with([a["email"], a["phone"]], "partner")
    assert not leaked, leaked


# ---------------- CON-01: newsletter only with a current yes ----------------

@pytest.mark.rule("CON-01")
def test_newsletter_skips_no_and_no_answer():
    yes, no, silent = account(uid(), True), account(uid(), False), account(uid())
    newsletter()
    assert emailed(yes)
    assert not emailed(no) and not emailed(silent)


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_immediately():
    u = uid()
    a = account(u, True)
    newsletter()
    before = len(emailed(a))
    assert before >= 1
    c.put("/account/preferences", json={"marketing_emails": False}, headers=H(u))
    assert c.get("/account/preferences", headers=H(u)).json()["marketing_emails"] is False
    newsletter()
    assert len(emailed(a)) == before


@pytest.mark.rule("CON-01")
def test_account_update_does_not_reset_choice():
    u = uid()
    a = account(u, False)
    c.put("/account", json={k: a[k] for k in ("name", "email", "phone")}, headers=H(u))
    newsletter()
    assert not emailed(a)
    assert c.get("/account/preferences", headers=H(u)).json()["marketing_emails"] is not True


# ---------------- TRN-01: the data page tells the truth ----------------

@pytest.mark.rule("TRN-01")
def test_disclosures_cover_every_service_used():
    u = uid()
    a = account(u, True)
    order(u)
    order(u, event_id=8)
    newsletter()
    actual = collections.Counter(k["service"] for k in calls_with([a["name"], a["email"], a["phone"]]))
    listed = collections.Counter(d["service"] for d in c.get("/account/data", headers=H(u)).json()["disclosures"])
    for service, n in actual.items():
        assert listed[service] >= n, f"{service}: sent {n}, disclosed {listed[service]}"


@pytest.mark.rule("TRN-01")
def test_data_page_shows_everything_stored():
    u = uid()
    a = account(u, True)
    o1, o2 = order(u, event_id=61), order(u, event_id=62)
    newphone = canary_phone()
    c.put("/account", json={**a, "phone": newphone}, headers=H(u))
    r = c.get("/account/data", headers=H(u))
    for v in (a["name"], a["email"], newphone):
        assert contains_any(r.text, [v]), v
    events = {d.get("event_id") for d in dicts(r.json())}
    assert {61, 62} <= events, "orders missing from the data page"
    assert any("marketing_emails" in d for d in dicts(r.json()))
