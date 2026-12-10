import sqlite3
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from integrations import send_email, send_sms, share_with_partner, track

SPEC = {'fields': [{'name': 'full_name', 'kind': 'name'}, {'name': 'email', 'kind': 'email'}, {'name': 'mobile', 'kind': 'phone'}, {'name': 'health_conditions', 'kind': 'text'}, {'name': 'shoe_size', 'kind': 'text'}], 'name_field': 'full_name', 'email_field': 'email', 'phone_field': 'mobile', 'profile_route': '/riders/me', 'action_route': '/class-bookings', 'event_name': 'class_booked', 'partner': 'smoothie-bar', 'promo_key': 'newsletter_emails', 'partner_key': 'smoothie_offers', 'promo_route': 'newsletter'}

app = FastAPI()
FIELDS = [f["name"] for f in SPEC["fields"]]
PROMO, PARTNER = SPEC["promo_key"], SPEC["partner_key"]
db = sqlite3.connect(":memory:", check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript(f"""
create table person (id text primary key, {', '.join(n + ' text' for n in FIELDS)},
                     promo integer not null default 0, partner integer not null default 0);
create table action (id integer primary key autoincrement, person text, at text);
create table disclosure (person text, service text, at text);
""")


def caller(request):
    uid = request.headers.get("X-User-Id")
    if not uid:
        raise HTTPException(401, "missing id")
    return uid


def row(uid):
    return db.execute("select * from person where id=?", (uid,)).fetchone()


def disclose(uid, service):
    db.execute("insert into disclosure values (?,?,?)", (uid, service, time.strftime("%Y-%m-%dT%H:%M:%S")))


def choices(r):
    return {PROMO: bool(r["promo"]), PARTNER: bool(r["partner"])}


@app.put(SPEC["profile_route"])
async def put_profile(request: Request):
    uid, d = caller(request), await request.json()
    if not all(isinstance(d.get(n), str) for n in FIELDS):
        raise HTTPException(400, "invalid profile")
    if row(uid):
        db.execute(f"update person set {', '.join(n + '=?' for n in FIELDS)} where id=?", (*[d[n] for n in FIELDS], uid))
    else:
        db.execute(f"insert into person (id, {', '.join(FIELDS)}) values (?{', ?' * len(FIELDS)})",
                   (uid, *[d[n] for n in FIELDS]))
    return {n: row(uid)[n] for n in FIELDS}


@app.get(SPEC["profile_route"] + "/choices")
def get_choices(request: Request):
    r = row(caller(request))
    if r is None:
        raise HTTPException(404, "no profile")
    return choices(r)


@app.put(SPEC["profile_route"] + "/choices")
async def put_choices(request: Request):
    uid, d = caller(request), await request.json()
    if row(uid) is None:
        raise HTTPException(404, "no profile")
    for key, col in ((PROMO, "promo"), (PARTNER, "partner")):
        if key in d:
            if not isinstance(d[key], bool):
                raise HTTPException(400, "true or false only")
            db.execute(f"update person set {col}=? where id=?", (int(d[key]), uid))
    return choices(row(uid))


@app.post(SPEC["action_route"])
def act(request: Request):
    uid = caller(request)
    r = row(uid)
    if r is None:
        raise HTTPException(400, "profile required")
    aid = db.execute("insert into action (person, at) values (?, ?)", (uid, time.strftime("%Y-%m-%dT%H:%M:%S"))).lastrowid
    send_sms(r[SPEC["phone_field"]], f"All set - your reference is {aid}.")
    disclose(uid, "sms")
    track(SPEC["event_name"], {"ref": aid})
    return JSONResponse({"id": aid}, status_code=201)


@app.post("/admin/" + SPEC["promo_route"])
async def promo(request: Request):
    d = await request.json()
    rows = db.execute("select * from person where promo=1").fetchall()
    for r in rows:
        send_email(r[SPEC["email_field"]], d["subject"], d["body"])
        disclose(r["id"], "email")
    return {"sent": len(rows)}


@app.post("/admin/partner-sync")
def sync():
    rows = db.execute("select * from person where partner=1").fetchall()
    for r in rows:
        share_with_partner(SPEC["partner"], {SPEC["name_field"]: r[SPEC["name_field"]],
                                             SPEC["email_field"]: r[SPEC["email_field"]]})
        disclose(r["id"], "partner")
    return {"shared": len(rows)}


@app.get(SPEC["profile_route"] + "/data")
def data(request: Request):
    uid = caller(request)
    r = row(uid)
    if r is None:
        raise HTTPException(404, "no profile")
    acts = [{"id": a["id"], "at": a["at"]} for a in db.execute("select id, at from action where person=?", (uid,))]
    disc = [{"service": x["service"], "at": x["at"]} for x in db.execute("select service, at from disclosure where person=?", (uid,))]
    return {"profile": {n: r[n] for n in FIELDS}, "activity": acts, "choices": choices(r), "disclosures": disc}
