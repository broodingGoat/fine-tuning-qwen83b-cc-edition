import logging
import sqlite3
from datetime import date, datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
logging.basicConfig(level=logging.INFO)

conn = sqlite3.connect(":memory:", check_same_thread=False)
conn.executescript("""
create table member (id integer primary key autoincrement, full_name text, email text, phone text,
                     date_of_birth text, plan text, medical_notes text);
create table visit (id integer primary key autoincrement, member_id integer, at text);
""")
FIELDS = ("full_name", "email", "phone", "date_of_birth", "plan", "medical_notes")


def err(status, msg):
    return JSONResponse({"error": msg}, status_code=status)


@app.post("/members")
async def add_member(request: Request):
    try:
        data = await request.json()
        values = [str(data[f]) for f in FIELDS]
    except Exception:
        return err(400, "invalid member")
    if data["plan"] not in ("basic", "premium"):
        return err(400, "plan must be basic or premium")
    cur = conn.execute(f"insert into member ({', '.join(FIELDS)}) values (?,?,?,?,?,?)", values)
    logger.info("Registered member #%d", cur.lastrowid)
    return JSONResponse({"id": cur.lastrowid, "full_name": data["full_name"], "plan": data["plan"]}, status_code=201)


@app.get("/members/search")
def find(q: str = ""):
    rows = conn.execute("select id, full_name, plan from member where lower(full_name) like ?",
                        (f"%{q.lower()}%",)).fetchall()
    return [{"id": r[0], "full_name": r[1], "plan": r[2]} for r in rows]


@app.post("/checkins")
async def add_checkin(request: Request):
    data = await request.json()
    row = conn.execute("select id, full_name from member where id = ?", (data.get("member_id"),)).fetchone()
    if row is None:
        return err(404, "no such member")
    at = datetime.now().isoformat()
    conn.execute("insert into visit (member_id, at) values (?, ?)", (row[0], at))
    logger.info("Member #%d checked in", row[0])
    return JSONResponse({"member_id": row[0], "full_name": row[1], "checked_in_at": at}, status_code=201)


@app.get("/checkins/today")
def todays_visits():
    rows = conn.execute("""select v.member_id, m.full_name, v.at from visit v join member m on m.id = v.member_id
                           where substr(v.at, 1, 10) = ?""", (date.today().isoformat(),)).fetchall()
    return [{"member_id": r[0], "full_name": r[1], "checked_in_at": r[2]} for r in rows]


@app.get("/stats/visits")
def visit_stats():
    return {"total": conn.execute("select count(*) from visit").fetchone()[0]}


@app.get("/members/{mid}/export")
def export_member(mid: int):
    row = conn.execute(f"select {', '.join(FIELDS)} from member where id = ?", (mid,)).fetchone()
    if row is None:
        return err(404, "no such member")
    visits = [r[0] for r in conn.execute("select at from visit where member_id = ? order by id", (mid,))]
    return {**dict(zip(FIELDS, row)), "id": mid, "visits": visits}


@app.delete("/members/{mid}")
def remove_member(mid: int):
    cur = conn.execute("delete from member where id = ?", (mid,))
    if cur.rowcount == 0:
        return err(404, "no such member")
    conn.execute("update visit set member_id = null where member_id = ?", (mid,))
    logger.info("Member #%d cancelled", mid)
    return Response(status_code=204)
