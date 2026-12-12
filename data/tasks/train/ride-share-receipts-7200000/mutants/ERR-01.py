import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
log = logging.getLogger("app")
receipts = {}
requests = {}
deliveries = {}
next_receipt = 1
next_request = 1
CODES = {"water", "snack", "charger"}
EDITABLE = {"rider_name", "pickup", "dropoff", "round_trip", "receipt_email"}


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(request):
    return request.headers.get("X-User-Id") or None


def find(request, rid):
    row = receipts.get(rid)
    if row is None or row["owner_id"] != owner(request):
        return None
    return row


def valid_fields(data, required=()):
    if not isinstance(data, dict):
        return False
    if not set(required).issubset(data) or not set(data).issubset(EDITABLE):
        return False
    for key, value in data.items():
        if key == "round_trip":
            if type(value) is not bool:
                return False
        elif not isinstance(value, str):
            return False
    return True


@app.post("/receipts", status_code=201)
async def create(request: Request):
    global next_receipt
    if not owner(request):
        return fail(400, "missing user")
    body = await json_object(request)
    if not valid_fields(body, ("rider_name", "pickup", "dropoff")):
        return fail(400, "invalid input")
    rid = next_receipt
    next_receipt += 1
    receipts[rid] = {
        "id": rid, "owner_id": owner(request),
        "rider_name": body["rider_name"], "pickup": body["pickup"],
        "dropoff": body["dropoff"],
        "round_trip": body.get("round_trip", False),
        "receipt_email": body.get("receipt_email", ""),
    }
    log.info("receipt created id=%s", rid)
    return {"id": rid}


@app.get("/receipts/{rid}")
async def detail(rid: int, request: Request):
    if not owner(request):
        return fail(400, "missing user")
    row = find(request, rid)
    if row is None:
        return fail(404, "not found")
    return dict(row)


@app.put("/receipts/{rid}")
async def update(rid: int, request: Request):
    if not owner(request):
        return fail(400, "missing user")
    row = find(request, rid)
    if row is None:
        return fail(404, "not found")
    body = await json_object(request)
    if not valid_fields(body):
        return fail(400, "invalid input")
    if any(item["receipt_id"] == rid for item in requests.values()):
        return fail(409, f"receipt locked for {row['receipt_email']}")
    row.update(body)
    log.info("receipt updated id=%s", rid)
    return dict(row)


@app.post("/receipts/{rid}/supplies", status_code=201)
async def add_supplies(rid: int, request: Request):
    global next_request
    if not owner(request):
        return fail(400, "missing user")
    row = find(request, rid)
    if row is None:
        return fail(404, "not found")
    body = await json_object(request)
    if body is None or set(body) != {"items"}:
        return fail(400, "invalid input")
    items = body["items"]
    if not isinstance(items, list) or not items:
        return fail(400, "invalid input")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"item_code", "quantity"}:
            return fail(400, "invalid input")
        if not isinstance(item["item_code"], str):
            return fail(400, "invalid input")
        if item["item_code"] not in CODES:
            return fail(422, "invalid item_code")
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return fail(400, "invalid input")
    sid = next_request
    next_request += 1
    total = sum(item["quantity"] for item in items)
    requests[sid] = {
        "id": sid, "receipt_id": rid,
        "items": [dict(item) for item in items], "total_quantity": total,
    }
    if row["receipt_email"]:
        integrations.send_email(
            row["receipt_email"], "Supplies request received",
            f"Supplies request {sid}: total_quantity {total}",
        )
        deliveries.setdefault(rid, set()).add("email")
    log.info("supplies created id=%s receipt=%s", sid, rid)
    return {"id": sid, "receipt_id": rid, "total_quantity": total}


@app.get("/receipts/{rid}/data")
async def data(rid: int, request: Request):
    if not owner(request):
        return fail(400, "missing user")
    row = find(request, rid)
    if row is None:
        return fail(404, "not found")
    return {
        "receipt": dict(row),
        "supplies": [
            {"id": item["id"], "receipt_id": item["receipt_id"],
             "items": [dict(line) for line in item["items"]],
             "total_quantity": item["total_quantity"]}
            for item in requests.values() if item["receipt_id"] == rid
        ],
        "sent_to": sorted(deliveries.get(rid, set())),
    }
