import json
import logging
import sqlite3

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

SPEC = {'route': '/accounts', 'fields': [{'name': 'contact_name', 'kind': 'name'}, {'name': 'contact_email', 'kind': 'email'}, {'name': 'contact_phone', 'kind': 'phone'}, {'name': 'tax_id', 'kind': 'idnum'}, {'name': 'delivery_address', 'kind': 'text'}, {'name': 'tier', 'kind': 'choice', 'choices': ['bronze', 'silver', 'gold']}, {'name': 'buying_notes', 'kind': 'text'}], 'list_fields': ['contact_name', 'tier'], 'detail_fields': ['contact_name', 'tier', 'buying_notes', 'delivery_address'], 'search_field': 'contact_name', 'patch_field': 'buying_notes', 'noun': 'wholesale account'}

app = FastAPI()
logger = logging.getLogger("app")
FIELDS = [f["name"] for f in SPEC["fields"]]
CHOICES = {f["name"]: f["choices"] for f in SPEC["fields"] if f["kind"] == "choice"}
db = sqlite3.connect(":memory:", check_same_thread=False)
db.row_factory = sqlite3.Row
db.execute("create table rec (id integer primary key autoincrement, owner text not null, "
           + ", ".join(f"{n} text" for n in FIELDS) + ")")
base = SPEC["route"]


def problem(status, message):
    return JSONResponse({"detail": message}, status_code=status)


def who(request):
    return request.headers.get("x-user-id") or ""


async def json_body(request):
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def valid(data, partial):
    for k, v in data.items():
        if k not in FIELDS or not isinstance(v, str):
            return False
        if k in CHOICES and v not in CHOICES[k]:
            return False
    return partial or all(k in data for k in FIELDS)


def shape(row, names):
    out = {"id": row["id"]}
    out.update({n: row[n] for n in names})
    return out


def mine(rid, request):
    return db.execute("select * from rec where id=? and owner=?", (rid, who(request))).fetchone()


@app.post(base)
async def create(request: Request):
    data = await json_body(request)
    if data is None or not valid(data, partial=False):
        return problem(400, "invalid input")
    cur = db.execute(f"insert into rec (owner, {', '.join(FIELDS)}) values (?{', ?' * len(FIELDS)})",
                     (who(request), *[data[n] for n in FIELDS]))
    logger.info("new %s #%d", SPEC["noun"], cur.lastrowid)
    row = db.execute("select * from rec where id=?", (cur.lastrowid,)).fetchone()
    return JSONResponse(shape(row, SPEC["list_fields"]), status_code=201)


@app.get(base)
def listing(request: Request):
    rows = db.execute("select * from rec where owner=? order by id", (who(request),))
    return [shape(r, SPEC["list_fields"]) for r in rows]


@app.get(base + "/search")
def search(request: Request, q: str = ""):
    col = SPEC["search_field"]
    rows = db.execute(f"select * from rec where owner=? and instr(lower({col}), ?) > 0 order by id",
                      (who(request), q.lower()))
    return [shape(r, SPEC["list_fields"]) for r in rows]


@app.get(base + "/{rid}")
def detail(rid: int, request: Request):
    row = mine(rid, request)
    return shape(row, SPEC["detail_fields"]) if row else problem(404, "not found")


@app.patch(base + "/{rid}")
async def edit(rid: int, request: Request):
    if not mine(rid, request):
        return problem(404, "not found")
    data = await json_body(request)
    if data is None or not valid(data, partial=True):
        return problem(400, "invalid input")
    for k, v in data.items():
        db.execute(f"update rec set {k}=? where id=?", (v, rid))
    return shape(mine(rid, request), SPEC["detail_fields"])


@app.delete(base + "/{rid}")
def remove(rid: int, request: Request):
    if db.execute("delete from rec where id=? and owner=?", (rid, who(request))).rowcount == 0:
        return problem(404, "not found")
    logger.info("deleted %s #%d", SPEC["noun"], rid)
    return Response(status_code=204)
