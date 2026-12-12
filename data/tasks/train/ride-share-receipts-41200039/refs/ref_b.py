import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
audit = logging.getLogger("app")
ledger = {}
next_receipt_id = 1


def reply_error(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def parse_object(request):
    try:
        obj = await request.json()
    except Exception:
        return None
    return obj if type(obj) is dict else None


def context(request, number=None):
    identity = request.headers.get("X-User-Id")
    if not identity:
        return None, reply_error(401, "missing user")
    if number is None:
        return identity, None
    entry = ledger.get(number)
    if entry is None or entry["user_id"] != identity:
        return None, reply_error(404, "receipt not found")
    return entry, None


@app.post("/receipts")
async def add(request: Request):
    global next_receipt_id
    identity, failure = context(request)
    if failure is not None:
        return failure
    fields = await parse_object(request)
    if fields is None:
        return reply_error(400, "invalid JSON object")
    required = ("rider_name", "pickup", "dropoff", "email", "trip_kind")
    if any(type(fields.get(key)) is not str for key in required):
        return reply_error(400, "invalid receipt fields")
    if type(fields.get("trip_note", "")) is not str:
        return reply_error(400, "invalid receipt fields")
    if fields["trip_kind"] not in {"standard", "shared"}:
        return reply_error(400, "trip_kind must be one of: standard, shared")

    number = next_receipt_id
    next_receipt_id += 1
    ledger[number] = {
        "user_id": identity,
        "details": {key: fields[key] for key in required},
        "trip_note": fields.get("trip_note", ""),
        "status": "draft",
    }
    audit.info("created receipt %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/receipts/{receipt_id}")
async def show(receipt_id: int, request: Request):
    entry, failure = context(request, receipt_id)
    if failure is not None:
        return failure
    details = entry["details"]
    audit.info("viewed receipt %d", receipt_id)
    return {
        "id": receipt_id,
        "rider_name": details["rider_name"],
        "pickup": details["pickup"],
        "dropoff": details["dropoff"],
        "trip_kind": details["trip_kind"],
        "status": entry["status"],
    }


@app.patch("/receipts/{receipt_id}")
async def revise(receipt_id: int, request: Request):
    entry, failure = context(request, receipt_id)
    if failure is not None:
        return failure
    fields = await parse_object(request)
    if fields is None or any(type(fields.get(k)) is not str for k in ("pickup", "dropoff")):
        return reply_error(400, "invalid receipt fields")
    if entry["status"] != "draft":
        return reply_error(409, "receipt already issued")
    entry["details"].update({key: fields[key] for key in ("pickup", "dropoff")})
    audit.info("amended receipt %d", receipt_id)
    return {"id": receipt_id, "status": "draft"}


@app.post("/receipts/{receipt_id}/issue")
async def finalize(receipt_id: int, request: Request):
    entry, failure = context(request, receipt_id)
    if failure is not None:
        return failure
    if await parse_object(request) is None:
        return reply_error(400, "invalid JSON object")
    if entry["status"] != "draft":
        return reply_error(409, "receipt already issued")
    entry["status"] = "issued"
    audit.info("issued receipt %d", receipt_id)
    return {"id": receipt_id, "status": "issued"}
