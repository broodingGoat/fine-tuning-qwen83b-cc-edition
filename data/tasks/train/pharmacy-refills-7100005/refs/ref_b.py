import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
kit_batches = []
sequence = {"request": 0, "batch": 0}
FIELDS = ("name", "dob", "drug", "prescriber", "refill_count")


def fail(code, message):
    return JSONResponse({"detail": message}, status_code=code)


async def read_body(request):
    try:
        data = await request.json()
        return data if type(data) is dict else None
    except Exception:
        return None


def validate(data, required=()):
    if data is None:
        return "Invalid JSON object"
    for key in required:
        if key not in data:
            return "Missing required field"
    for key in ("name", "dob"):
        if key in data and (type(data[key]) is not str or
                            (key == "name" and not data[key].strip())):
            return "Invalid " + key
    if "drug" in data:
        if type(data["drug"]) is not str:
            return "Invalid drug"
        if data["drug"] not in ("metformin", "albuterol"):
            return "drug must be one of: metformin, albuterol"
    if "prescriber" in data and data["prescriber"] is not None and type(data["prescriber"]) is not str:
        return "Invalid prescriber"
    if "refill_count" in data and (
        type(data["refill_count"]) is not int or data["refill_count"] < 0
    ):
        return "Invalid refill_count"
    return None


def find(rid, user):
    row = records.get(rid)
    if row is None or row["_user"] != user:
        return None
    return row


def display(row):
    return {key: value for key, value in row.items() if not key.startswith("_")}


def identity(user):
    return None if user else fail(400, "Missing user header")


@app.post("/requests")
async def add(request: Request, x_user_id: str | None = Header(None)):
    denied = identity(x_user_id)
    if denied is not None:
        return denied
    data = await read_body(request)
    issue = validate(data, ("name", "dob", "drug"))
    if issue:
        return fail(400, issue)
    sequence["request"] += 1
    rid = sequence["request"]
    row = dict(id=rid, name=data["name"], dob=data["dob"], drug=data["drug"],
               prescriber=data.get("prescriber"), refill_count=data.get("refill_count", 0),
               _user=x_user_id)
    records[rid] = row
    logger.info("created refill request %d", rid)
    return {"id": rid}


@app.get("/requests/{request_id}")
def detail(request_id: int, x_user_id: str | None = Header(None)):
    denied = identity(x_user_id)
    if denied is not None:
        return denied
    row = find(request_id, x_user_id)
    return display(row) if row is not None else fail(404, "Request not found")


@app.put("/requests/{request_id}")
async def change(request_id: int, request: Request,
                 x_user_id: str | None = Header(None)):
    denied = identity(x_user_id)
    if denied is not None:
        return denied
    row = find(request_id, x_user_id)
    if row is None:
        return fail(404, "Request not found")
    data = await read_body(request)
    issue = validate(data)
    if issue:
        return fail(400, issue)
    if any(batch["request_id"] == request_id for batch in kit_batches):
        return fail(400, "Request cannot be changed after a kit batch")
    row.update({key: value for key, value in data.items() if key in FIELDS})
    logger.info("changed refill request %d", request_id)
    return display(row)


@app.post("/requests/{request_id}/kits")
async def kits(request_id: int, request: Request,
               x_user_id: str | None = Header(None)):
    denied = identity(x_user_id)
    if denied is not None:
        return denied
    row = find(request_id, x_user_id)
    if row is None:
        return fail(404, "Request not found")
    data = await read_body(request)
    if data is None or type(data.get("items")) is not list or not data["items"]:
        return fail(400, "Invalid items")
    items = []
    for line in data["items"]:
        if (type(line) is not dict or type(line.get("code")) is not str
                or not line["code"].strip()
                or type(line.get("quantity")) is not int or line["quantity"] < 1):
            return fail(400, "Invalid item")
        items.append({"code": line["code"], "quantity": line["quantity"]})
    sequence["batch"] += 1
    batch = dict(id=sequence["batch"], request_id=request_id, items=items,
                 total=sum(line["quantity"] for line in items))
    kit_batches.append(batch)
    integrations.share_with_partner(
        "kit-fulfillment",
        dict(request_id=request_id, name=row["name"], drug=row["drug"], items=items),
    )
    row["_sent_to"] = {"kit-fulfillment"}
    logger.info("created kit batch %d", batch["id"])
    return batch


@app.get("/my-data")
def overview(x_user_id: str | None = Header(None)):
    denied = identity(x_user_id)
    if denied is not None:
        return denied
    mine = [row for row in records.values() if row["_user"] == x_user_id]
    mine_ids = {row["id"] for row in mine}
    return {
        "requests": [display(row) for row in mine],
        "kits": [dict(batch) for batch in kit_batches
                 if batch["request_id"] in mine_ids],
        "sent_to": sorted(set().union(
            *(row.get("_sent_to", set()) for row in mine)
        )),
    }
