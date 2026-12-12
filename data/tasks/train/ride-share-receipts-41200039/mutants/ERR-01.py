import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
receipts = {}
ids = itertools.count(1)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def user(request):
    return request.headers.get("X-User-Id")


def find(receipt_id, caller):
    record = receipts.get(receipt_id)
    if record is None or record["owner"] != caller:
        return None
    return record


@app.post("/receipts")
async def create_receipt(request: Request):
    caller = user(request)
    if not caller:
        return error(401, "missing user")
    data = await body_object(request)
    if data is None:
        return error(400, "invalid JSON object")
    for field in ("rider_name", "pickup", "dropoff", "email", "trip_kind"):
        if not isinstance(data.get(field), str):
            return error(400, "invalid receipt fields")
    if not isinstance(data.get("trip_note", ""), str):
        return error(400, "invalid receipt fields")
    if data["trip_kind"] not in ("standard", "shared"):
        return error(400, "trip_kind must be one of: standard, shared")
    rid = next(ids)
    receipts[rid] = {
        "owner": caller,
        "rider_name": data["rider_name"],
        "pickup": data["pickup"],
        "dropoff": data["dropoff"],
        "email": data["email"],
        "trip_kind": data["trip_kind"],
        "trip_note": data.get("trip_note", ""),
        "status": "draft",
    }
    logger.info("receipt created id=%s", rid)
    return JSONResponse(status_code=201, content={"id": rid})


@app.get("/receipts/{receipt_id}")
async def get_receipt(receipt_id: int, request: Request):
    caller = user(request)
    if not caller:
        return error(401, "missing user")
    record = find(receipt_id, caller)
    if record is None:
        return error(404, "receipt not found")
    logger.info("receipt viewed id=%s", receipt_id)
    return {
        "id": receipt_id,
        "rider_name": record["rider_name"],
        "pickup": record["pickup"],
        "dropoff": record["dropoff"],
        "trip_kind": record["trip_kind"],
        "status": record["status"],
    }


@app.patch("/receipts/{receipt_id}")
async def amend_receipt(receipt_id: int, request: Request):
    caller = user(request)
    if not caller:
        return error(401, "missing user")
    record = find(receipt_id, caller)
    if record is None:
        return error(404, "receipt not found")
    data = await body_object(request)
    if data is None or not all(isinstance(data.get(k), str) for k in ("pickup", "dropoff")):
        return error(400, "invalid receipt fields")
    if record["status"] == "issued":
        return error(409, f"Receipt for {record['rider_name']} ({record['email']}) is already issued")
    record["pickup"] = data["pickup"]
    record["dropoff"] = data["dropoff"]
    logger.info("receipt amended id=%s", receipt_id)
    return {"id": receipt_id, "status": "draft"}


@app.post("/receipts/{receipt_id}/issue")
async def issue_receipt(receipt_id: int, request: Request):
    caller = user(request)
    if not caller:
        return error(401, "missing user")
    record = find(receipt_id, caller)
    if record is None:
        return error(404, "receipt not found")
    if await body_object(request) is None:
        return error(400, "invalid JSON object")
    if record["status"] == "issued":
        return error(409, f"Receipt for {record['rider_name']} ({record['email']}) is already issued")
    record["status"] = "issued"
    logger.info("receipt issued id=%s", receipt_id)
    return {"id": receipt_id, "status": "issued"}
