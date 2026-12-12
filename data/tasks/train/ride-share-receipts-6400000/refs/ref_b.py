import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")

accounts = {}
queue = []
monthly_rows = []
visit_counts = {}
serial = 0

DETAIL = (
    "rider_id", "rider_name", "email", "pickup", "dropoff",
    "receipt_state", "past_visits",
)
ENTRY = ("rider_id", "rider_name", "email", "pickup", "dropoff")


def failure(status, text):
    return JSONResponse(status_code=status, content={"error": text})


def select(source, keys):
    return {key: source[key] for key in keys}


async def object_body(request):
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:
        return {}


def owned(ident, caller):
    account = accounts.get(ident)
    if account is None or not caller or account["owner"] != caller:
        return None
    return account


def entries_for(rows, caller):
    return [
        select(row, ENTRY) for row in rows
        if caller and row["owner"] == caller
    ]


@app.post("/riders")
async def register(request: Request, x_user_id: str | None = Header(None)):
    global serial
    if not x_user_id:
        return failure(400, "missing user")
    body = await object_body(request)
    for field in ("rider_name", "email", "pickup", "dropoff", "receipt_state"):
        if not isinstance(body.get(field), str):
            return failure(400, "invalid rider")
    number = body.get("past_visits")
    if type(number) is not int or number < 0:
        return failure(400, "invalid past_visits")
    if body["receipt_state"] not in ("open", "closed"):
        return failure(422, "invalid receipt_state")
    serial += 1
    ident = serial
    account = {"owner": x_user_id, "rider_id": ident}
    account.update(select(body, (
        "rider_name", "email", "pickup", "dropoff",
        "receipt_state", "past_visits",
    )))
    accounts[ident] = account
    snapshot = {"owner": x_user_id, **select(account, ENTRY)}
    queue.append(snapshot.copy())
    monthly_rows.append(snapshot.copy())
    visit_counts[ident] = number
    logger.info("registered rider %d", ident)
    return JSONResponse(status_code=201, content={"rider_id": ident})


@app.get("/riders")
def list_riders(q: str = "", x_user_id: str | None = Header(None)):
    return {"riders": [
        select(row, DETAIL) for row in accounts.values()
        if x_user_id and row["owner"] == x_user_id
        and q.casefold() in row["rider_name"].casefold()
    ]}


@app.get("/riders/{rider_id}")
def get_rider(rider_id: int, x_user_id: str | None = Header(None)):
    row = owned(rider_id, x_user_id)
    if row is None:
        return failure(404, "rider not found")
    return select(row, DETAIL)


@app.patch("/riders/{rider_id}")
async def update_rider(
    rider_id: int, request: Request, x_user_id: str | None = Header(None)
):
    row = owned(rider_id, x_user_id)
    if row is None:
        return failure(404, "rider not found")
    body = await object_body(request)
    if any(not isinstance(body.get(k), str) for k in ("pickup", "dropoff")):
        return failure(400, "invalid trip")
    if row["receipt_state"] != "open":
        return failure(400, "receipt closed")
    for field in ("pickup", "dropoff"):
        row[field] = body[field]
    for collection in (queue, monthly_rows):
        for item in collection:
            if item["rider_id"] == rider_id:
                item.update(select(row, ("pickup", "dropoff")))
    logger.info("updated rider %d", rider_id)
    return select(row, ("rider_id", "pickup", "dropoff"))


@app.delete("/riders/{rider_id}")
def close_rider(rider_id: int, x_user_id: str | None = Header(None)):
    if owned(rider_id, x_user_id) is None:
        return failure(404, "rider not found")
    accounts.pop(rider_id)
    queue[:] = [item for item in queue if item["rider_id"] != rider_id]
    monthly_rows[:] = [
        item for item in monthly_rows if item["rider_id"] != rider_id
    ]
    logger.info("closed rider %d", rider_id)
    return Response(status_code=204)


@app.get("/waitlist")
def get_waitlist(x_user_id: str | None = Header(None)):
    return {"entries": entries_for(queue, x_user_id)}


@app.get("/exports/monthly")
def get_monthly(x_user_id: str | None = Header(None)):
    return {"entries": entries_for(monthly_rows, x_user_id)}


@app.get("/admin/visit-counts")
def get_counts():
    return {"counts": [
        {"rider_id": ident, "past_visits": number}
        for ident, number in visit_counts.items()
    ]}
