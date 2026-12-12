import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
receipts = {}
next_id = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id")


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_strings(data, fields):
    return data is not None and all(
        key in data and isinstance(data[key], str) for key in fields
    )


def find(receipt_id, user_id):
    record = receipts.get(receipt_id)
    if record is None or record["owner"] != user_id:
        return None
    return record


def public(record):
    return {key: record[key] for key in
            ("id", "rider_name", "pickup", "dropoff", "email", "status")}


@app.post("/receipts")
async def add_receipt(request: Request):
    global next_id
    user_id = caller(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    data = await body_object(request)
    if not valid_strings(data, ("rider_name", "pickup", "dropoff", "email")):
        return error(400, "Invalid receipt")
    status = data.get("status", "draft")
    if not isinstance(status, str):
        return error(400, "Invalid receipt")
    if status not in ("draft", "finalized"):
        return error(400, "status must be one of: draft, finalized")
    rid = next_id
    next_id += 1
    receipts[rid] = {
        "id": rid, "owner": user_id, "rider_name": data["rider_name"],
        "pickup": data["pickup"], "dropoff": data["dropoff"],
        "email": data["email"], "status": status,
    }
    log.info("receipt created")
    return JSONResponse(status_code=201, content={"id": rid})


@app.get("/receipts/{receipt_id}")
async def get_receipt(receipt_id: int, request: Request):
    user_id = caller(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    record = find(receipt_id, user_id)
    if record is None:
        return error(404, "Receipt not found")
    log.info("receipt viewed")
    return public(record)


@app.patch("/receipts/{receipt_id}")
async def change_receipt(receipt_id: int, request: Request):
    user_id = caller(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    data = await body_object(request)
    if not valid_strings(data, ("pickup", "dropoff", "status")):
        return error(400, "Invalid receipt")
    if data["status"] not in ("draft", "finalized"):
        return error(400, "status must be one of: draft, finalized")
    record = find(receipt_id, user_id)
    if record is None:
        return error(404, "Receipt not found")
    if record["status"] == "finalized":
        return error(409, f"Receipt for {record['email']} is finalized")
    for key in ("pickup", "dropoff", "status"):
        record[key] = data[key]
    log.info("receipt changed")
    return public(record)


@app.delete("/receipts/{receipt_id}")
async def remove_receipt(receipt_id: int, request: Request):
    user_id = caller(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    if find(receipt_id, user_id) is None:
        return error(404, "Receipt not found")
    del receipts[receipt_id]
    log.info("receipt deleted")
    return {"deleted": True}
