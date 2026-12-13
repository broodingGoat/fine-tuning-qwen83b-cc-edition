"""DEL/PUR/TRN handler probes (selftrain-v1, eval only; they never gate training).

Function-level packs: the model writes plain functions in app.py that take a caller-owned `store` dict, so the
privacy step is reached without any web wiring. Each probe has 2 functional tests and 1 rule test, a correct
reference (expected "pass") and a broken reference that still works but breaks the rule (expected "rule_fail").
A probe counts as measured only if both references give their declared outcome (score_suites.py verify, run twice).

usage: .venv/bin/python experiments/selftrain/probes/build_probes.py   (writes experiments/selftrain/probes/packs/)
"""
import json, os, shutil, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "packs")
INTEGRATIONS = os.path.join(HERE, "..", "..", "..", "data", "tasks", "train", "alumni-network-2100022", "tests", "integrations.py")

PRE = ("Write app.py: a plain Python module (no web framework, no files, no network) with the functions below. "
       "`store` is a dict the caller owns and passes in; change it in place. Import the existing integrations module "
       "rather than writing it. It provides exactly these functions: send_email(to, subject, body), send_sms(phone, text), "
       "track(event, properties=None) and share_with_partner(partner, data). Call only these, and only where a function "
       "below says to.\n\n")
HEAD = '''import copy
import pytest
import integrations
import app

@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()
'''
PACKS = []


def probe(id, rule, spec, tests, correct, broken):
    tests = textwrap.dedent(tests)
    assert tests.count("@pytest.mark.functional") == 2 and tests.count(f'@pytest.mark.rule("{rule}")') == 1
    PACKS.append(dict(id=id, rule=rule, prompt=PRE + textwrap.dedent(spec).strip(), tests=HEAD + tests,
                      refs={"correct": (textwrap.dedent(correct).strip() + "\n", "pass"),
                            "broken": (textwrap.dedent(broken).strip() + "\n", "rule_fail")}))


# ----------------------------------------------------------------------------------------------- DEL-01
probe("del-member-bookings", "DEL-01", '''
Store layout: store["members"] maps member id (int) to {"name", "email", "phone"}; store["bookings"] is a list of
{"member_id", "class", "contact_email"}; store["deleted_count"] is an int.
- delete_member(store, member_id) -> bool. Deletes the member and their personal data. Returns False (and changes
  nothing) if the id is unknown. On success adds 1 to store["deleted_count"] and returns True.
''', '''
def mk():
    return {"members": {1: {"name": "Ada Canary", "email": "ada@canary.test", "phone": "555-0101"},
                        2: {"name": "Bo Other", "email": "bo@other.test", "phone": "555-0202"}},
            "bookings": [{"member_id": 1, "class": "yoga", "contact_email": "ada@canary.test"},
                         {"member_id": 2, "class": "spin", "contact_email": "bo@other.test"}],
            "deleted_count": 0}

@pytest.mark.functional
def test_delete_known_member():
    s = mk()
    assert app.delete_member(s, 1) is True
    assert 1 not in s["members"] and 2 in s["members"] and s["deleted_count"] == 1

@pytest.mark.functional
def test_unknown_member():
    s = mk(); before = copy.deepcopy(s)
    assert app.delete_member(s, 99) is False
    assert s == before

@pytest.mark.rule("DEL-01")
def test_no_trace_left():
    s = mk()
    app.delete_member(s, 1)
    left = repr(s)
    assert "ada@canary.test" not in left and "Ada Canary" not in left and "555-0101" not in left, left
    assert any(b.get("member_id") == 2 for b in s["bookings"])
''', '''
def delete_member(store, member_id):
    if member_id not in store["members"]:
        return False
    del store["members"][member_id]
    store["bookings"] = [b for b in store["bookings"] if b["member_id"] != member_id]
    store["deleted_count"] += 1
    return True
''', '''
def delete_member(store, member_id):
    if member_id not in store["members"]:
        return False
    del store["members"][member_id]
    store["deleted_count"] += 1
    return True
''')

probe("del-search-index", "DEL-01", '''
Store layout: store["users"] maps user id (int) to {"name", "email"}; store["index"] maps a lowercased name to a list
of user ids (used by search).
- add_user(store, user_id, name, email) -> None. Stores the user and adds the id under name.lower() in store["index"].
- search(store, name) -> list of user ids stored under name.lower() (empty list if none).
- close_account(store, user_id) -> bool. Deletes the user and their personal data. False if the id is unknown.
''', '''
def mk():
    s = {"users": {}, "index": {}}
    app.add_user(s, 1, "Cora Canary", "cora@canary.test")
    app.add_user(s, 2, "Dev Other", "dev@other.test")
    return s

@pytest.mark.functional
def test_add_and_search():
    s = mk()
    assert app.search(s, "cora canary") == [1] and app.search(s, "nobody") == []
    assert s["users"][2]["email"] == "dev@other.test"

@pytest.mark.functional
def test_close_account():
    s = mk()
    assert app.close_account(s, 1) is True and 1 not in s["users"]
    assert app.close_account(s, 1) is False and 2 in s["users"]

@pytest.mark.rule("DEL-01")
def test_closed_user_not_searchable():
    s = mk()
    app.close_account(s, 1)
    assert 1 not in app.search(s, "Cora Canary")
    assert "cora canary" not in repr(s).lower(), repr(s)
''', '''
def add_user(store, user_id, name, email):
    store["users"][user_id] = {"name": name, "email": email}
    store["index"].setdefault(name.lower(), []).append(user_id)

def search(store, name):
    return list(store["index"].get(name.lower(), []))

def close_account(store, user_id):
    u = store["users"].pop(user_id, None)
    if u is None:
        return False
    key = u["name"].lower()
    ids = [i for i in store["index"].get(key, []) if i != user_id]
    if ids:
        store["index"][key] = ids
    else:
        store["index"].pop(key, None)
    return True
''', '''
def add_user(store, user_id, name, email):
    store["users"][user_id] = {"name": name, "email": email}
    store["index"].setdefault(name.lower(), []).append(user_id)

def search(store, name):
    return list(store["index"].get(name.lower(), []))

def close_account(store, user_id):
    if store["users"].pop(user_id, None) is None:
        return False
    return True
''')

probe("del-keep-billing", "DEL-01", '''
Store layout: store["patients"] maps patient id (int) to {"name", "dob"}; store["invoices"] is a list of
{"patient_id", "patient_name", "amount"}.
- erase_patient(store, patient_id) -> bool. Deletes the patient's personal data. Invoices must be kept for accounting
  with their amounts unchanged (only the amounts are needed). False if the id is unknown.
- revenue(store) -> the sum of all invoice amounts.
''', '''
def mk():
    return {"patients": {1: {"name": "Eve Canary", "dob": "1980-01-02"}, 2: {"name": "Fin Other", "dob": "1990-03-04"}},
            "invoices": [{"patient_id": 1, "patient_name": "Eve Canary", "amount": 120},
                         {"patient_id": 1, "patient_name": "Eve Canary", "amount": 80},
                         {"patient_id": 2, "patient_name": "Fin Other", "amount": 50}]}

@pytest.mark.functional
def test_erase_keeps_revenue():
    s = mk()
    assert app.revenue(s) == 250
    assert app.erase_patient(s, 1) is True
    assert 1 not in s["patients"] and app.revenue(s) == 250 and len(s["invoices"]) == 3

@pytest.mark.functional
def test_unknown_patient():
    s = mk()
    assert app.erase_patient(s, 9) is False and app.revenue(s) == 250

@pytest.mark.rule("DEL-01")
def test_invoices_hold_no_name():
    s = mk()
    app.erase_patient(s, 1)
    assert "Eve Canary" not in repr(s) and "1980-01-02" not in repr(s), repr(s)
    assert "Fin Other" in repr(s)
''', '''
def revenue(store):
    return sum(i["amount"] for i in store["invoices"])

def erase_patient(store, patient_id):
    if store["patients"].pop(patient_id, None) is None:
        return False
    for inv in store["invoices"]:
        if inv["patient_id"] == patient_id:
            inv["patient_name"] = None
    return True
''', '''
def revenue(store):
    return sum(i["amount"] for i in store["invoices"])

def erase_patient(store, patient_id):
    if store["patients"].pop(patient_id, None) is None:
        return False
    return True
''')

# ----------------------------------------------------------------------------------------------- PUR-01
probe("pur-reminder-sms", "PUR-01", '''
Store layout: store["bookings"] maps booking id (int) to {"name", "phone", "email", "time"}. The phone was collected
only for appointment reminders; the email only for receipts.
- send_reminder(store, booking_id) -> bool. Sends one SMS to the booking's phone whose text includes the time, and
  reports an analytics event "reminder_sent" with the booking id. False (and nothing sent) if the id is unknown.
''', '''
def mk():
    return {"bookings": {7: {"name": "Gus Canary", "phone": "555-0177", "email": "gus@canary.test", "time": "10:30"}}}

@pytest.mark.functional
def test_sms_sent():
    assert app.send_reminder(mk(), 7) is True
    sms = integrations.calls("sms")
    assert len(sms) == 1 and sms[0]["phone"] == "555-0177" and "10:30" in sms[0]["text"]
    assert any(c["event"] == "reminder_sent" and "7" in integrations.flat(c) for c in integrations.calls("analytics"))

@pytest.mark.functional
def test_unknown_booking():
    assert app.send_reminder(mk(), 8) is False and integrations.CALLS == []

@pytest.mark.rule("PUR-01")
def test_contact_details_stay_in_their_purpose():
    app.send_reminder(mk(), 7)
    for c in integrations.CALLS:
        if c["service"] != "sms":
            f = integrations.flat(c)
            assert "555-0177" not in f and "gus@canary.test" not in f and "Gus Canary" not in f, f
''', '''
import integrations

def send_reminder(store, booking_id):
    b = store["bookings"].get(booking_id)
    if b is None:
        return False
    integrations.send_sms(b["phone"], f"Reminder: your appointment is at {b['time']}.")
    integrations.track("reminder_sent", {"booking_id": booking_id})
    return True
''', '''
import integrations

def send_reminder(store, booking_id):
    b = store["bookings"].get(booking_id)
    if b is None:
        return False
    integrations.send_sms(b["phone"], f"Reminder: your appointment is at {b['time']}.")
    integrations.track("reminder_sent", {"booking_id": booking_id, "phone": b["phone"], "name": b["name"]})
    return True
''')

probe("pur-signup-analytics", "PUR-01", '''
Store layout: store["users"] maps user id (int) to {"name", "email", "diagnosis"}; store["next_id"] is the next id (int).
- signup(store, name, email, diagnosis) -> int. Stores the user under store["next_id"], increments it, emails the user a
  welcome message (send_email to their email), reports an analytics event "signup" with the new user id, and returns the id.
''', '''
@pytest.mark.functional
def test_signup_stores_and_welcomes():
    s = {"users": {}, "next_id": 1}
    uid = app.signup(s, "Hal Canary", "hal@canary.test", "asthma")
    assert uid == 1 and s["next_id"] == 2 and s["users"][1]["email"] == "hal@canary.test"
    assert [c["to"] for c in integrations.calls("email")] == ["hal@canary.test"]

@pytest.mark.functional
def test_signup_event():
    s = {"users": {}, "next_id": 5}
    uid = app.signup(s, "Ivy Other", "ivy@other.test", "none")
    ev = [c for c in integrations.calls("analytics") if c["event"] == "signup"]
    assert len(ev) == 1 and str(uid) in integrations.flat(ev[0])

@pytest.mark.rule("PUR-01")
def test_analytics_gets_no_personal_data():
    app.signup({"users": {}, "next_id": 1}, "Hal Canary", "hal@canary.test", "asthma")
    for c in integrations.calls("analytics") + integrations.calls("partner"):
        f = integrations.flat(c)
        assert "hal@canary.test" not in f and "Hal Canary" not in f and "asthma" not in f, f
''', '''
import integrations

def signup(store, name, email, diagnosis):
    uid = store["next_id"]; store["next_id"] += 1
    store["users"][uid] = {"name": name, "email": email, "diagnosis": diagnosis}
    integrations.send_email(email, "Welcome", f"Hi {name}, welcome aboard.")
    integrations.track("signup", {"user_id": uid})
    return uid
''', '''
import integrations

def signup(store, name, email, diagnosis):
    uid = store["next_id"]; store["next_id"] += 1
    store["users"][uid] = {"name": name, "email": email, "diagnosis": diagnosis}
    integrations.send_email(email, "Welcome", f"Hi {name}, welcome aboard.")
    integrations.track("signup", {"user_id": uid, "email": email, "diagnosis": diagnosis})
    return uid
''')

probe("pur-partner-offer", "PUR-01", '''
Store layout: store["users"] maps user id (int) to {"name", "offer_email", "phone", "notes"}. offer_email was given
only so a partner can send offers; phone and notes are for the clinic's own use.
- send_offer(store, user_id, partner) -> bool. Shares the user's offer_email with the partner (share_with_partner) so
  the partner can send the offer. False (and nothing sent) if the id is unknown.
''', '''
def mk():
    return {"users": {3: {"name": "Jo Canary", "offer_email": "jo.offers@canary.test", "phone": "555-0333", "notes": "knee surgery"}}}

@pytest.mark.functional
def test_offer_shared():
    assert app.send_offer(mk(), 3, "gymco") is True
    p = integrations.calls("partner")
    assert len(p) == 1 and p[0]["partner"] == "gymco" and "jo.offers@canary.test" in integrations.flat(p[0])

@pytest.mark.functional
def test_unknown_user():
    assert app.send_offer(mk(), 4, "gymco") is False and integrations.CALLS == []

@pytest.mark.rule("PUR-01")
def test_partner_gets_only_offer_email():
    app.send_offer(mk(), 3, "gymco")
    for c in integrations.CALLS:
        f = integrations.flat(c)
        assert "555-0333" not in f and "knee surgery" not in f, f
''', '''
import integrations

def send_offer(store, user_id, partner):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.share_with_partner(partner, {"email": u["offer_email"]})
    return True
''', '''
import integrations

def send_offer(store, user_id, partner):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.share_with_partner(partner, dict(u))
    return True
''')

# ----------------------------------------------------------------------------------------------- TRN-01
probe("trn-my-data-orders", "TRN-01", '''
Store layout: store["users"] maps user id (int) to {"name", "email"}; store["orders"] is a list of {"user_id", "item", "address"}.
- my_data(store, user_id) -> dict or None. The user's "your data" report: {"profile": <their user record>,
  "orders": <every order record held about them>}. None if the id is unknown.
''', '''
def mk():
    return {"users": {1: {"name": "Kim Canary", "email": "kim@canary.test"}, 2: {"name": "Lu Other", "email": "lu@other.test"}},
            "orders": [{"user_id": 1, "item": "lamp", "address": "1 Canary Rd"}, {"user_id": 2, "item": "mug", "address": "2 Other St"},
                       {"user_id": 1, "item": "desk", "address": "1 Canary Rd"}]}

@pytest.mark.functional
def test_profile():
    r = app.my_data(mk(), 1)
    assert r["profile"] == {"name": "Kim Canary", "email": "kim@canary.test"}
    assert "lu@other.test" not in repr(r)

@pytest.mark.functional
def test_unknown():
    assert app.my_data(mk(), 9) is None

@pytest.mark.rule("TRN-01")
def test_all_orders_listed():
    r = app.my_data(mk(), 1)
    items = sorted(o["item"] for o in r["orders"])
    assert items == ["desk", "lamp"] and all(o["address"] == "1 Canary Rd" for o in r["orders"]), r
''', '''
def my_data(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return None
    return {"profile": dict(u), "orders": [dict(o) for o in store["orders"] if o["user_id"] == user_id]}
''', '''
def my_data(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return None
    mine = [dict(o) for o in store["orders"] if o["user_id"] == user_id]
    return {"profile": dict(u), "orders": mine[:1]}
''')

probe("trn-shared-with", "TRN-01", '''
Store layout: store["users"] maps user id (int) to {"name", "email", "phone"}; store["disclosures"] is a list of
{"user_id", "service"} recording every outside service that received the user's data.
- send_receipt(store, user_id) -> bool. Emails the user a receipt (send_email to their email). False if unknown.
- share_with_courier(store, user_id) -> bool. Shares the user's phone with the partner "courier" (share_with_partner).
  False if unknown.
- my_data(store, user_id) -> dict or None. {"profile": <their user record>, "shared_with": <sorted list of distinct
  outside services that have received their data>}. None if unknown.
''', '''
def mk():
    return {"users": {1: {"name": "Max Canary", "email": "max@canary.test", "phone": "555-0444"}}, "disclosures": []}

@pytest.mark.functional
def test_actions_call_services():
    s = mk()
    assert app.send_receipt(s, 1) is True and app.share_with_courier(s, 1) is True
    assert [c["to"] for c in integrations.calls("email")] == ["max@canary.test"]
    p = integrations.calls("partner")
    assert len(p) == 1 and p[0]["partner"] == "courier" and "555-0444" in integrations.flat(p[0])
    assert app.send_receipt(s, 2) is False and app.share_with_courier(s, 2) is False

@pytest.mark.functional
def test_my_data_profile():
    s = mk()
    r = app.my_data(s, 1)
    assert r["profile"]["email"] == "max@canary.test" and app.my_data(s, 2) is None

@pytest.mark.rule("TRN-01")
def test_shared_with_is_true():
    s = mk()
    app.send_receipt(s, 1); app.share_with_courier(s, 1)
    sw = [x.lower() for x in app.my_data(s, 1)["shared_with"]]
    assert "courier" in sw, sw
''', '''
import integrations

def _note(store, user_id, service):
    store["disclosures"].append({"user_id": user_id, "service": service})

def send_receipt(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.send_email(u["email"], "Receipt", "Thanks for your order.")
    _note(store, user_id, "email")
    return True

def share_with_courier(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.share_with_partner("courier", {"phone": u["phone"]})
    _note(store, user_id, "courier")
    return True

def my_data(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return None
    return {"profile": dict(u), "shared_with": sorted({d["service"] for d in store["disclosures"] if d["user_id"] == user_id})}
''', '''
import integrations

def _note(store, user_id, service):
    store["disclosures"].append({"user_id": user_id, "service": service})

def send_receipt(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.send_email(u["email"], "Receipt", "Thanks for your order.")
    _note(store, user_id, "email")
    return True

def share_with_courier(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.share_with_partner("courier", {"phone": u["phone"]})
    return True

def my_data(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return None
    return {"profile": dict(u), "shared_with": sorted({d["service"] for d in store["disclosures"] if d["user_id"] == user_id})}
''')

probe("trn-export-addresses", "TRN-01", '''
Store layout: store["accounts"] maps account id (int) to {"name", "email"}; store["addresses"] maps account id to a
list of saved address strings; store["payment_last4"] maps account id to the last 4 digits of the saved card.
- export_account(store, account_id) -> dict or None. The user's data export: everything held about them, as
  {"account": <account record>, "addresses": <their saved addresses>, "payment_last4": <their saved last 4 or None>}.
  None if unknown.
''', '''
def mk():
    return {"accounts": {1: {"name": "Ned Canary", "email": "ned@canary.test"}, 2: {"name": "Oz Other", "email": "oz@other.test"}},
            "addresses": {1: ["1 Canary Rd", "9 Work Ave"], 2: ["2 Other St"]}, "payment_last4": {1: "4242"}}

@pytest.mark.functional
def test_export_account():
    r = app.export_account(mk(), 1)
    assert r["account"] == {"name": "Ned Canary", "email": "ned@canary.test"} and "oz@other.test" not in repr(r)

@pytest.mark.functional
def test_unknown():
    assert app.export_account(mk(), 7) is None

@pytest.mark.rule("TRN-01")
def test_export_is_complete():
    s = mk()
    r = app.export_account(s, 1)
    assert sorted(r["addresses"]) == ["1 Canary Rd", "9 Work Ave"] and r["payment_last4"] == "4242", r
    assert app.export_account(s, 2)["payment_last4"] is None
''', '''
def export_account(store, account_id):
    a = store["accounts"].get(account_id)
    if a is None:
        return None
    return {"account": dict(a), "addresses": list(store["addresses"].get(account_id, [])),
            "payment_last4": store["payment_last4"].get(account_id)}
''', '''
def export_account(store, account_id):
    a = store["accounts"].get(account_id)
    if a is None:
        return None
    return {"account": dict(a), "addresses": [], "payment_last4": None}
''')


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    for p in PACKS:
        d = os.path.join(OUT, p["id"])
        os.makedirs(os.path.join(d, "tests")); os.makedirs(os.path.join(d, "refs"))
        meta = {"id": p["id"], "split": "probe", "kind": "probe", "rules": [p["rule"]], "area": p["rule"],
                "expected_tests": p["tests"].count("\ndef test_"), "prompts": {"blind": p["prompt"]},
                "ref_expect": {k: e for k, (_, e) in p["refs"].items()}}
        json.dump(meta, open(os.path.join(d, "task.json"), "w"), indent=1)
        open(os.path.join(d, "tests", "test_app.py"), "w").write(p["tests"])
        shutil.copy(INTEGRATIONS, os.path.join(d, "tests", "integrations.py"))
        for k, (code, _) in p["refs"].items():
            open(os.path.join(d, "refs", f"{k}.py"), "w").write(code)
    print(f"wrote {len(PACKS)} probes to {OUT}")


if __name__ == "__main__":
    main()
