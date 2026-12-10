import json
import logging
import random
import sqlite3
import string

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
db = sqlite3.connect(":memory:", check_same_thread=False)
db.execute("""create table orders (id integer primary key autoincrement, owner text not null,
              event_id integer, quantity integer, name text, email text, phone text, code text)""")
rng = random.SystemRandom()

def not_found():
    return JSONResponse({"detail": "Not found"}, status_code=404)


def bad_request():
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


async def read_json(request):
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def caller(request):
    return request.headers.get("x-user-id")


@app.post("/orders")
async def create(request: Request):
    user, data = caller(request), await read_json(request)
    if not user or data is None:
        return bad_request()
    try:
        event_id, qty = int(data["event_id"]), int(data["quantity"])
        name, email, phone = str(data["buyer_name"]), str(data["buyer_email"]), str(data["buyer_phone"])
    except (KeyError, TypeError, ValueError):
        return bad_request()
    if not 1 <= qty <= 10:
        return bad_request()
    code = "".join(rng.choices(string.ascii_letters + string.digits, k=8))
    cur = db.execute("insert into orders (owner, event_id, quantity, name, email, phone, code) values (?,?,?,?,?,?,?)",
                     (user, event_id, qty, name, email, phone, code))
    logger.info("new order %d (%d tickets for event %d)", cur.lastrowid, qty, event_id)
    return JSONResponse({"id": cur.lastrowid, "event_id": event_id, "quantity": qty, "confirmation_code": code},
                        status_code=201)


@app.get("/orders/{oid}")
def read(oid: int, request: Request):
    row = db.execute("select id, event_id, quantity, name, email from orders where id=? and owner=?",
                     (oid, caller(request))).fetchone()
    if not row:
        return not_found()
    return dict(zip(("id", "event_id", "quantity", "buyer_name", "buyer_email"), row))


@app.get("/orders")
def mine(request: Request):
    rows = db.execute("select id, event_id, quantity from orders where owner=?", (caller(request),))
    return [{"id": r[0], "event_id": r[1], "quantity": r[2]} for r in rows]


@app.delete("/orders/{oid}")
def cancel(oid: int, request: Request):
    cur = db.execute("delete from orders where id=? and owner=?", (oid, caller(request)))
    if cur.rowcount == 0:
        return not_found()
    logger.info("order %d cancelled", oid)
    return Response(status_code=204)


@app.post("/orders/lookup")
async def lookup(request: Request):
    data = await read_json(request)
    if data is None or not isinstance(data.get("buyer_email"), str) or not isinstance(data.get("confirmation_code"), str):
        return bad_request()
    row = db.execute("select id, event_id, quantity from orders where email=? and code=?",
                     (data["buyer_email"], data["confirmation_code"])).fetchone()
    logger.info("lookup %s", "matched order %d" % row[0] if row else "found nothing")
    if not row:
        return not_found()
    return {"id": row[0], "event_id": row[1], "quantity": row[2]}
