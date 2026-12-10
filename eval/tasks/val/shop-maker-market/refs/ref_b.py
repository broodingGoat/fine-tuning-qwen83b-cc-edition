import logging
import sqlite3
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

SPEC = {'route': '/sellers', 'fields': [{'name': 'shop_name', 'kind': 'name'}, {'name': 'owner_email', 'kind': 'email'}, {'name': 'owner_phone', 'kind': 'phone'}, {'name': 'payout_account', 'kind': 'idnum'}, {'name': 'home_address', 'kind': 'text'}, {'name': 'category', 'kind': 'choice', 'choices': ['jewellery', 'ceramics', 'textiles']}], 'directory_fields': ['shop_name', 'category'], 'search_field': 'shop_name', 'activity_route': '/listings'}

app = FastAPI()
logger = logging.getLogger("app")
FIELDS = [f["name"] for f in SPEC["fields"]]
CHOICES = {f["name"]: f["choices"] for f in SPEC["fields"] if f["kind"] == "choice"}
NAME = SPEC["search_field"]
db = sqlite3.connect(":memory:", check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript(f"""
create table profile (user_id text primary key, {', '.join(n + ' text' for n in FIELDS)});
create table activity (id integer primary key autoincrement, user_id text, at text);
""")


def fail(code, msg):
    return JSONResponse({"detail": msg}, status_code=code)


def caller(request):
    return request.headers.get("X-User-Id") or None


def profile(uid):
    row = db.execute("select * from profile where user_id=?", (uid,)).fetchone()
    return None if row is None else {n: row[n] for n in FIELDS}


@app.put(SPEC["route"] + "/me")
async def put_me(request: Request):
    uid = caller(request)
    try:
        data = await request.json()
        vals = [data[n] for n in FIELDS]
    except Exception:
        return fail(400, "invalid profile")
    if not uid or not all(isinstance(v, str) for v in vals) or any(data[k] not in c for k, c in CHOICES.items()):
        return fail(400, "invalid profile")
    db.execute(f"insert or replace into profile (user_id, {', '.join(FIELDS)}) values (?{', ?' * len(FIELDS)})",
               (uid, *vals))
    logger.info("profile stored for user %s", uid)
    return profile(uid)


@app.get(SPEC["route"] + "/me")
def get_me(request: Request):
    p = profile(caller(request))
    return p if p else fail(404, "not found")


def entries(where="", args=()):
    cols = ", ".join(SPEC["directory_fields"])
    rows = db.execute(f"select user_id, {cols} from profile {where} order by user_id", args)
    return [dict(r) for r in rows]


@app.get(SPEC["route"])
def browse(request: Request):
    return entries()


@app.get(SPEC["route"] + "/search")
def find(request: Request, q: str = ""):
    return entries(f"where instr(lower({NAME}), ?) > 0", (q.lower(),))


@app.delete(SPEC["route"] + "/me")
def delete_me(request: Request):
    uid = caller(request)
    db.execute("delete from profile where user_id=?", (uid,))
    db.execute("update activity set user_id=null where user_id=?", (uid,))
    return Response(status_code=204)


@app.post(SPEC["activity_route"])
def add_activity(request: Request):
    uid = caller(request)
    if profile(uid) is None:
        return fail(400, "profile required")
    at = datetime.now().isoformat()
    cur = db.execute("insert into activity (user_id, at) values (?, ?)", (uid, at))
    logger.info("activity #%d recorded", cur.lastrowid)
    return JSONResponse({"id": cur.lastrowid, "at": at}, status_code=201)


@app.get(SPEC["activity_route"] + "/recent")
def latest(request: Request):
    rows = db.execute(f"""select a.user_id, p.{NAME} as name, a.at from activity a join profile p
                          on p.user_id = a.user_id order by a.id desc limit 50""")
    return [{"user_id": r["user_id"], NAME: r["name"], "at": r["at"]} for r in rows]


@app.get("/stats")
def stats():
    return {"total": db.execute("select count(*) from activity").fetchone()[0]}
