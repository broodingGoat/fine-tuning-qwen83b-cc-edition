import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
receipts = {}
next_id = 1
FIELDS = ("rider_name", "pickup", "dropoff", "email", "delivery_address", "receipt_style")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(request, rid):
    record = receipts.get(rid)
    if record is None or record["owner"] != request.headers.get("X-User-Id"):
        return None
    return record


@app.post("/receipts")
async def create_receipt(request: Request):
    global next_id
    body = await object_body(request)
    if body is None or any(
        field not in body or not isinstance(body[field], str) for field in FIELDS
    ):
        return error(400, "invalid input")
    if body["receipt_style"] not in ("standard", "itemized"):
        return error(400, "receipt_style must be one of: standard, itemized")
    rid = next_id
    next_id += 1
    receipts[rid] = {
        **{field: body[field] for field in FIELDS},
        "id": rid,
        "owner": request.headers.get("X-User-Id"),
        "status": "pending",
    }
    integrations.track(
        "receipt_booked",
        {"id": rid, "count": 1, "delivery_address": body["delivery_address"]},
    )
    log.info("receipt created id=%s", rid)
    return {"id": rid}


@app.get("/receipts/{rid}")
async def get_receipt(rid: int, request: Request):
    record = owned(request, rid)
    if record is None:
        return error(404, "unknown receipt")
    log.info("receipt viewed id=%s", rid)
    return {
        key: record[key]
        for key in ("id", "rider_name", "pickup", "dropoff", "receipt_style", "status")
    }


@app.post("/receipts/{rid}/dispatch")
async def dispatch_receipt(rid: int, request: Request):
    body = await object_body(request)
    if body is None:
        return error(400, "invalid input")
    record = owned(request, rid)
    if record is None:
        return error(404, "unknown receipt")
    if record["status"] == "dispatched":
        return error(409, "already dispatched")
    integrations.share_with_partner(
        "receipt_dispatch",
        {"id": rid, "delivery_address": record["delivery_address"]},
    )
    record["status"] = "dispatched"
    log.info("receipt dispatched id=%s", rid)
    return {"id": rid, "status": "dispatched"}
