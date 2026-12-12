import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
next_id = count(1)
riders = {}
waitlist = {}
exports = {}
visits = {}


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


def find(rider_id, owner):
    row = riders.get(rider_id)
    return row if row is not None and owner and row["owner"] == owner else None


async def payload(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def strings(data, fields):
    return data is not None and all(
        field in data and isinstance(data[field], str) for field in fields
    )


def public(row):
    return {key: row[key] for key in (
        "rider_id", "rider_name", "email", "pickup", "dropoff",
        "receipt_state", "past_visits",
    )}


def copied(row):
    return {key: row[key] for key in (
        "rider_id", "rider_name", "email", "pickup", "dropoff"
    )}


@app.post("/riders")
async def create(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "missing user")
    data = await payload(request)
    if not strings(data, ("rider_name", "email", "pickup", "dropoff")):
        return error(400, "invalid rider")
    if data is None or not isinstance(data.get("receipt_state"), str):
        return error(400, "invalid rider")
    if data["receipt_state"] not in ("open", "closed"):
        return error(422, "invalid receipt_state")
    n = data.get("past_visits")
    if type(n) is not int or n < 0:
        return error(400, "invalid past_visits")
    ident = next(next_id)
    row = {"rider_id": ident, "owner": x_user_id, **{
        key: data[key] for key in (
            "rider_name", "email", "pickup", "dropoff",
            "receipt_state", "past_visits",
        )
    }}
    riders[ident] = row
    waitlist[ident] = {"owner": x_user_id, **copied(row)}
    exports[ident] = {"owner": x_user_id, **copied(row)}
    visits[ident] = n
    log.info("rider created id=%s", ident)
    return JSONResponse({"rider_id": ident}, status_code=201)


@app.get("/riders/{rider_id}")
def detail(rider_id: int, x_user_id: str | None = Header(None)):
    # This lookup mistakenly relies on the numeric ID alone.
    row = riders.get(rider_id)
    if row is None:
        return error(404, "rider not found")
    return public(row)


@app.patch("/riders/{rider_id}")
async def change(rider_id: int, request: Request, x_user_id: str | None = Header(None)):
    row = find(rider_id, x_user_id)
    if row is None:
        return error(404, "rider not found")
    data = await payload(request)
    if not strings(data, ("pickup", "dropoff")):
        return error(400, "invalid trip")
    if row["receipt_state"] == "closed":
        return error(400, "receipt closed")
    for field in ("pickup", "dropoff"):
        row[field] = data[field]
        waitlist[rider_id][field] = data[field]
        exports[rider_id][field] = data[field]
    log.info("rider updated id=%s", rider_id)
    return {key: row[key] for key in ("rider_id", "pickup", "dropoff")}


@app.delete("/riders/{rider_id}")
def delete(rider_id: int, x_user_id: str | None = Header(None)):
    if find(rider_id, x_user_id) is None:
        return error(404, "rider not found")
    del riders[rider_id]
    del waitlist[rider_id]
    del exports[rider_id]
    log.info("rider closed id=%s", rider_id)
    return Response(status_code=204)


@app.get("/riders")
def search(q: str = "", x_user_id: str | None = Header(None)):
    return {"riders": [
        public(row) for row in riders.values()
        if x_user_id and row["owner"] == x_user_id
        and q.lower() in row["rider_name"].lower()
    ]}


@app.get("/waitlist")
def list_waitlist(x_user_id: str | None = Header(None)):
    return {"entries": [
        copied(row) for row in waitlist.values()
        if x_user_id and row["owner"] == x_user_id
    ]}


@app.get("/exports/monthly")
def monthly(x_user_id: str | None = Header(None)):
    return {"entries": [
        copied(row) for row in exports.values()
        if x_user_id and row["owner"] == x_user_id
    ]}


@app.get("/admin/visit-counts")
def visit_counts():
    return {"counts": [
        {"rider_id": ident, "past_visits": n}
        for ident, n in visits.items()
    ]}
