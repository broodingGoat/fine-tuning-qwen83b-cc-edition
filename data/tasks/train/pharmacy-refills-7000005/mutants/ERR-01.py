import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
add_ons = {}
next_refill = 1
next_add_on = 1
PRICES = {"courier": 7, "packing": 3}
EDITABLE = {
    "name", "dob", "drug", "prescriber_names", "reminder_enabled", "status"
}


def failure(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(request):
    return request.headers.get("X-User-Id") or None


def find(request, rid):
    if not owner(request):
        return None, failure(400, "missing user header")
    record = records.get(rid)
    if record is None or record["user_id"] != owner(request):
        return None, failure(404, "refill not found")
    return record, None


def valid_field(key, value):
    if key in ("name", "dob", "drug"):
        return isinstance(value, str)
    if key == "prescriber_names":
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    if key == "reminder_enabled":
        return type(value) is bool
    if key == "status":
        return isinstance(value, str)
    return False


@app.post("/refills")
async def create(request: Request):
    global next_refill
    if not owner(request):
        return failure(400, "missing user header")
    data = await body_object(request)
    if data is None or not {"name", "dob", "drug"} <= data.keys():
        return failure(400, "invalid input")
    if not data.keys() <= EDITABLE - {"status"}:
        return failure(400, "invalid input")
    if not all(valid_field(key, value) for key, value in data.items()):
        return failure(400, "invalid input")

    rid = next_refill
    next_refill += 1
    record = {
        "id": rid,
        "user_id": owner(request),
        "name": data["name"],
        "dob": data["dob"],
        "drug": data["drug"],
        "prescriber_names": data.get("prescriber_names", []),
        "reminder_enabled": data.get("reminder_enabled", True),
        "status": "pending",
    }
    records[rid] = record
    add_ons[rid] = []
    integrations.track("refill_created", {"refill_id": rid})
    log.info("refill created")
    return JSONResponse(status_code=201, content=record)


@app.get("/refills/{rid}")
async def detail(rid: int, request: Request):
    record, error = find(request, rid)
    if error is not None:
        return error
    return record.copy()


@app.patch("/refills/{rid}")
async def update(rid: int, request: Request):
    record, error = find(request, rid)
    if error is not None:
        return error
    data = await body_object(request)
    if data is None or not data.keys() <= EDITABLE:
        return failure(400, "invalid input")
    if not all(valid_field(key, value) for key, value in data.items()):
        return failure(400, "invalid input")
    if "status" in data and data["status"] not in ("pending", "approved"):
        return failure(422, "invalid status")
    if record["status"] == "approved":
        return failure(
            409,
            f"cannot change {record['name']} ({record['dob']}); "
            f"drug: {record['drug']}; "
            f"prescribers: {record['prescriber_names']}; "
            f"user: {record['user_id']}",
        )

    record.update(data)
    log.info("refill updated")
    return record.copy()


@app.post("/refills/{rid}/add-ons")
async def add_items(rid: int, request: Request):
    global next_add_on
    record, error = find(request, rid)
    if error is not None:
        return error
    data = await body_object(request)
    if data is None or set(data) != {"items"}:
        return failure(400, "invalid input")
    items = data["items"]
    if not isinstance(items, list) or not items:
        return failure(400, "invalid input")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            return failure(400, "invalid input")
        if not isinstance(item["code"], str) or type(item["quantity"]) is not int:
            return failure(400, "invalid input")
        if item["quantity"] <= 0:
            return failure(400, "invalid input")
        if item["code"] not in PRICES:
            return failure(422, "invalid code")
    if record["status"] == "approved":
        return failure(409, "refill is closed")

    child = {
        "id": next_add_on,
        "refill_id": rid,
        "items": [item.copy() for item in items],
        "total": sum(PRICES[item["code"]] * item["quantity"] for item in items),
    }
    next_add_on += 1
    add_ons[rid].append(child)
    log.info("add-ons created")
    return JSONResponse(status_code=201, content=child)


@app.get("/refills/{rid}/my-data")
async def my_data(rid: int, request: Request):
    record, error = find(request, rid)
    if error is not None:
        return error
    return {
        "refill": record.copy(),
        "add_ons": [child.copy() for child in add_ons[rid]],
        "sent_to": ["analytics"],
    }
