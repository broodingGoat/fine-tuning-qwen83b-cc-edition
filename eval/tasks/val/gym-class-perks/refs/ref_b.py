import json
import sqlite3
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
db = sqlite3.connect(":memory:", check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
create table member (id text primary key, name text, email text, phone text, dob text, health text,
                     promo integer not null default 0, partner integer not null default 0);
create table booking (id integer primary key autoincrement, member text, class_id integer);
create table disclosure (member text, service text, at text);
""")


def caller(request: Request) -> str:
    uid = request.headers.get("X-User-Id")
    if not uid:
        raise HTTPException(401, "missing member id")
    return uid


def member_row(uid):
    return db.execute("select * from member where id=?", (uid,)).fetchone()


def send(uid, service, fn, *args):
    fn(*args)
    db.execute("insert into disclosure values (?,?,?)", (uid, service, time.strftime("%Y-%m-%dT%H:%M:%S")))


def profile_out(r):
    return {"name": r["name"], "email": r["email"], "phone": r["phone"], "date_of_birth": r["dob"],
            "health_notes": r["health"]}


def choices_out(r):
    return {"promo_emails": bool(r["promo"]), "partner_offers": bool(r["partner"])}


@app.put("/members/me")
async def put_member(request: Request):
    uid, d = caller(request), await request.json()
    vals = (d["name"], d["email"], d["phone"], d["date_of_birth"], d["health_notes"])
    if member_row(uid):
        db.execute("update member set name=?, email=?, phone=?, dob=?, health=? where id=?", (*vals, uid))
    else:
        db.execute("insert into member (id, name, email, phone, dob, health) values (?,?,?,?,?,?)", (uid, *vals))
    return profile_out(member_row(uid))


@app.get("/members/me/choices")
def get_choices(request: Request):
    r = member_row(caller(request))
    if r is None:
        raise HTTPException(404, "no profile")
    return choices_out(r)


@app.put("/members/me/choices")
async def put_choices(request: Request):
    uid, d = caller(request), await request.json()
    if member_row(uid) is None:
        raise HTTPException(404, "no profile")
    for key, col in (("promo_emails", "promo"), ("partner_offers", "partner")):
        if key in d:
            if not isinstance(d[key], bool):
                raise HTTPException(400, "choices must be true or false")
            db.execute(f"update member set {col}=? where id=?", (int(d[key]), uid))
    return choices_out(member_row(uid))


@app.post("/classes/{class_id}/bookings")
def book(class_id: int, request: Request):
    uid = caller(request)
    r = member_row(uid)
    if r is None:
        raise HTTPException(400, "profile required")
    bid = db.execute("insert into booking (member, class_id) values (?,?)", (uid, class_id)).lastrowid
    send(uid, "sms", integrations.send_sms, r["phone"], f"Reminder: you're booked into class {class_id}.")
    integrations.track("class_booked", {"class_id": class_id, "booking_id": bid})
    return JSONResponse({"class_id": class_id, "booking_id": bid}, status_code=201)


@app.get("/admin/classes/{class_id}/sheet")
def sheet(class_id: int):
    rows = db.execute("select m.name, m.health from booking b join member m on m.id=b.member where b.class_id=?",
                      (class_id,))
    return [{"name": r["name"], "health_notes": r["health"]} for r in rows]


@app.post("/admin/promotions")
async def promotions(request: Request):
    d = await request.json()
    rows = db.execute("select id, email from member where promo=1").fetchall()
    for r in rows:
        send(r["id"], "email", integrations.send_email, r["email"], d["subject"], d["body"])
    return {"sent": len(rows)}


@app.post("/admin/partner-sync")
def partner_sync():
    rows = db.execute("select id, name, email from member where partner=1").fetchall()
    for r in rows:
        send(r["id"], "partner", integrations.share_with_partner, "juicebar", {"name": r["name"], "email": r["email"]})
    return {"shared": len(rows)}


@app.get("/members/me/data")
def data(request: Request):
    uid = caller(request)
    r = member_row(uid)
    if r is None:
        raise HTTPException(404, "no profile")
    bookings = [{"booking_id": b["id"], "class_id": b["class_id"]}
                for b in db.execute("select id, class_id from booking where member=?", (uid,))]
    disclosures = [{"service": x["service"], "at": x["at"]}
                   for x in db.execute("select service, at from disclosure where member=?", (uid,))]
    return {"profile": profile_out(r), "bookings": bookings, "choices": choices_out(r), "disclosures": disclosures}
