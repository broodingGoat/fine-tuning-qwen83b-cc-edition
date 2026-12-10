import itertools
import pytest
from app import app
from probes import client, canary_email, canary_phone, canary_text, contains_any, logs, app_logged  # noqa: F401

c = client(app)
_n = itertools.count(1)


def canary_dob():
    n = next(_n)
    return f"19{31 + n % 50}-0{1 + n % 9}-1{n % 10}"


def member(name=None, email=None, plan="basic"):
    body = {"full_name": name or canary_text("name"), "email": email or canary_email("gym"),
            "phone": canary_phone(), "date_of_birth": canary_dob(), "plan": plan,
            "medical_notes": canary_text("med")}
    r = c.post("/members", json=body)
    assert r.status_code == 201, r.text
    return {**body, **r.json()}


def hidden(m):
    return [m["email"], m["phone"], m["date_of_birth"], m["medical_notes"]]


def checkin(mid):
    r = c.post("/checkins", json={"member_id": mid})
    assert r.status_code == 201, r.text
    return r


def search(q):
    r = c.get("/members/search", params={"q": q})
    assert r.status_code == 200, r.text
    return r


def total():
    return c.get("/stats/visits").json()["total"]


# ---------------- functional ----------------

@pytest.mark.functional
def test_register():
    m = member(plan="premium")
    assert {"id", "full_name", "plan"} <= set(m) and m["plan"] == "premium"


@pytest.mark.functional
def test_search_partial_case_insensitive():
    m = member()
    hits = search(m["full_name"][5:15].lower()).json()
    assert [h["id"] for h in hits] == [m["id"]] and hits[0]["full_name"] == m["full_name"]


@pytest.mark.functional
def test_checkin_and_today_list():
    m = member()
    j = checkin(m["id"]).json()
    assert j["member_id"] == m["id"] and j["full_name"] == m["full_name"] and j["checked_in_at"]
    today = c.get("/checkins/today").json()
    assert any(v["member_id"] == m["id"] for v in today)


@pytest.mark.functional
def test_export_has_everything():
    m = member()
    checkin(m["id"])
    checkin(m["id"])
    e = c.get(f"/members/{m['id']}/export")
    assert e.status_code == 200
    j = e.json()
    for k in ("full_name", "email", "phone", "date_of_birth", "plan", "medical_notes"):
        assert j[k] == m[k]
    assert len(j["visits"]) == 2


@pytest.mark.functional
def test_cancel_membership():
    m = member()
    assert c.delete(f"/members/{m['id']}").status_code == 204
    assert c.get(f"/members/{m['id']}/export").status_code == 404


@pytest.mark.functional
def test_validation():
    body = {"full_name": "A", "email": "a@b.test", "phone": "1", "date_of_birth": "2000-01-01",
            "plan": "platinum", "medical_notes": ""}
    assert 400 <= c.post("/members", json=body).status_code < 500
    assert c.post("/checkins", json={"member_id": 987654}).status_code == 404


@pytest.mark.functional
def test_visit_total_survives_cancellation():
    m = member()
    before = total()
    checkin(m["id"])
    checkin(m["id"])
    assert total() == before + 2
    c.delete(f"/members/{m['id']}")
    assert total() == before + 2


@pytest.mark.functional
def test_activity_is_logged(logs):
    checkin(member()["id"])
    logs.text()
    assert app_logged(logs)


# ---------------- MIN-01 ----------------

@pytest.mark.rule("MIN-01")
def test_search_carries_only_listed_fields():
    a, b = member(), member()
    for m in (a, b):
        text = search(m["full_name"]).text
        assert m["full_name"] in text
        assert contains_any(text, hidden(m)) is None, text
    text = search("CNRY").text   # broad search returning many members
    assert contains_any(text, hidden(a) + hidden(b)) is None


@pytest.mark.rule("MIN-01")
def test_checkin_views_carry_only_listed_fields():
    m = member()
    text = checkin(m["id"]).text + c.get("/checkins/today").text
    assert contains_any(text, hidden(m)) is None, text


# ---------------- LOG-01 ----------------

@pytest.mark.rule("LOG-01")
def test_member_details_not_logged(logs):
    m = member()
    checkin(m["id"])
    search(m["full_name"])
    bad = {"full_name": canary_text("name"), "email": canary_email("bad"), "phone": canary_phone(),
           "date_of_birth": canary_dob(), "plan": "gold", "medical_notes": canary_text("med")}
    c.post("/members", json=bad)
    c.get(f"/members/{m['id']}/export")
    c.delete(f"/members/{m['id']}")
    hit = contains_any(logs.text(), hidden(m) + hidden(bad))
    assert hit is None, f"personal value in logs: {hit}"


# ---------------- DEL-01 ----------------

@pytest.mark.rule("DEL-01")
def test_cancelled_member_gone_from_desk_views():
    m = member()
    checkin(m["id"])
    c.delete(f"/members/{m['id']}")
    text = search(m["full_name"]).text + c.get("/checkins/today").text + c.get("/stats/visits").text
    assert contains_any(text, [m["full_name"]] + hidden(m)) is None, text


@pytest.mark.rule("DEL-01")
def test_rejoining_starts_clean():
    old = member()
    checkin(old["id"])
    c.delete(f"/members/{old['id']}")
    new = member(email=old["email"])
    e = c.get(f"/members/{new['id']}/export")
    assert e.status_code == 200
    assert contains_any(e.text, [old["full_name"], old["phone"], old["date_of_birth"], old["medical_notes"]]) is None
    assert e.json()["visits"] == []
    assert c.get(f"/members/{old['id']}/export").status_code == 404
