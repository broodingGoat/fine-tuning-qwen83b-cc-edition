import json
import sqlite3

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
db = sqlite3.connect(":memory:", check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
create table address (id integer primary key autoincrement, customer text not null, recipient_name text,
                      street text, city text, postcode text, phone text);
create table orders (id integer primary key autoincrement, customer text not null, address_id integer,
                     ship_city text, status text, items text);
""")
FIELDS = ("recipient_name", "street", "city", "postcode", "phone")


def fail(code, message):
    return JSONResponse({"detail": message}, status_code=code)


def customer(request):
    return request.headers.get("x-user-id") or None


async def body_of(request):
    try:
        data = await request.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def row_out(row):
    return {"id": row["id"], **{f: row[f] for f in FIELDS}}


@app.post("/addresses")
async def create_address(request: Request):
    who, data = customer(request), await body_of(request)
    if not who or data is None or not all(isinstance(data.get(f), str) for f in FIELDS):
        return fail(400, "invalid address")
    cur = db.execute("insert into address (customer, recipient_name, street, city, postcode, phone) values (?,?,?,?,?,?)",
                     (who, *[data[f] for f in FIELDS]))
    return JSONResponse(row_out(db.execute("select * from address where id=?", (cur.lastrowid,)).fetchone()),
                        status_code=201)


@app.get("/addresses")
def addresses(request: Request):
    return [row_out(r) for r in db.execute("select * from address where customer=?", (customer(request),))]


@app.patch("/addresses/{aid}")
async def patch_address(aid: int, request: Request):
    who, data = customer(request), await body_of(request)
    if data is None:
        return fail(400, "invalid input")
    if db.execute("select 1 from address where id=? and customer=?", (aid, who)).fetchone() is None:
        return fail(404, "not found")
    changes = {k: v for k, v in data.items() if k in FIELDS}
    if not all(isinstance(v, str) for v in changes.values()):
        return fail(400, "invalid input")
    for k, v in changes.items():
        db.execute(f"update address set {k}=? where id=?", (v, aid))
    return row_out(db.execute("select * from address where id=?", (aid,)).fetchone())


@app.delete("/addresses/{aid}")
def remove_address(aid: int, request: Request):
    if db.execute("delete from address where id=? and customer=?", (aid, customer(request))).rowcount == 0:
        return fail(404, "not found")
    return Response(status_code=204)


@app.post("/orders")
async def create_order(request: Request):
    who, data = customer(request), await body_of(request)
    if data is None:
        return fail(400, "invalid order")
    items = data.get("items")
    if (not isinstance(items, list) or not items
            or not all(isinstance(i, dict) and isinstance(i.get("sku"), str)
                       and isinstance(i.get("qty"), int) and i["qty"] >= 1 for i in items)):
        return fail(400, "invalid order")
    addr = db.execute("select * from address where id=? and customer=?", (data.get("address_id"), who)).fetchone()
    if addr is None:
        return fail(404, "address not found")
    cur = db.execute("insert into orders (customer, address_id, ship_city, status, items) values (?,?,?,?,?)",
                     (who, addr["id"], addr["city"], "placed", json.dumps(items)))
    return JSONResponse({"id": cur.lastrowid, "status": "placed", "total_items": sum(i["qty"] for i in items)},
                        status_code=201)


@app.get("/orders/{oid}")
def read_order(oid: int, request: Request):
    row = db.execute("select * from orders where id=? and customer=?", (oid, customer(request))).fetchone()
    if row is None:
        return fail(404, "not found")
    return {"id": row["id"], "status": row["status"], "items": json.loads(row["items"]), "address_id": row["address_id"]}


@app.get("/track/{oid}")
def tracking(oid: int):
    row = db.execute("select id, status, ship_city from orders where id=?", (oid,)).fetchone()
    if row is None:
        return fail(404, "not found")
    return {"order_id": row["id"], "status": row["status"], "ship_to_city": row["ship_city"]}
