import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.trips = {}
app.state.receipts = {}
app.state.next_trip = 1
app.state.next_receipt = 1
logger = logging.getLogger("app")

TRIP_FIELDS = (
    "id", "rider_name", "email", "trip_stops",
    "receipt_enabled", "trip_state",
)


def fail(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def object_from(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if type(value) is dict else None


def owned(request, trip_id):
    record = app.state.trips.get(trip_id)
    user = request.headers.get("X-User-Id")
    if record is None or not user or record["_owner"] != user:
        return None
    return record


def display(record):
    return {field: record[field] for field in TRIP_FIELDS}


def trip_problem(obj, new):
    if obj is None:
        return fail(400, "invalid input")
    types = {
        "rider_name": str, "email": str, "trip_stops": list,
        "receipt_enabled": bool,
    }
    if not new:
        types["trip_state"] = str
    if new and not {"rider_name", "email"} <= obj.keys():
        return fail(400, "missing field")
    for field, value in obj.items():
        if field not in types or type(value) is not types[field]:
            return fail(400, "invalid input")
    if "trip_stops" in obj and any(
        type(stop) is not str for stop in obj["trip_stops"]
    ):
        return fail(400, "invalid input")
    if obj.get("trip_state", "open") not in ("open", "closed"):
        return fail(422, "invalid trip_state")
    return None


def items_ok(obj):
    if obj is None or set(obj) != {"items"}:
        return False
    lines = obj["items"]
    if type(lines) is not list or not lines:
        return False
    for line in lines:
        if type(line) is not dict or set(line) != {"name", "quantity"}:
            return False
        if type(line["name"]) is not str:
            return False
        if type(line["quantity"]) is not int or line["quantity"] < 1:
            return False
    return True


@app.post("/trips")
async def add_trip(request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return fail(400, "missing caller")
    obj = await object_from(request)
    issue = trip_problem(obj, new=True)
    if issue is not None:
        return issue
    number = app.state.next_trip
    app.state.next_trip += 1
    app.state.trips[number] = {
        "id": number,
        "rider_name": obj["rider_name"],
        "email": obj["email"],
        "trip_stops": list(obj.get("trip_stops", [])),
        "receipt_enabled": obj.get("receipt_enabled", True),
        "trip_state": "open",
        "_owner": user,
        "_sent_to": set(),
    }
    logger.info("created trip %d", number)
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/trips/{trip_id}")
async def read_trip(trip_id: int, request: Request):
    record = owned(request, trip_id)
    if record is None:
        return fail(404, "trip not found")
    return display(record)


@app.patch("/trips/{trip_id}")
async def edit_trip(trip_id: int, request: Request):
    record = owned(request, trip_id)
    if record is None:
        return fail(404, "trip not found")
    changes = await object_from(request)
    issue = trip_problem(changes, new=False)
    if issue is not None:
        return issue
    record.update(changes)
    logger.info("updated trip %d", trip_id)
    return display(record)


@app.post("/trips/{trip_id}/receipts")
async def add_receipt(trip_id: int, request: Request):
    record = owned(request, trip_id)
    if record is None:
        return fail(404, "trip not found")
    obj = await object_from(request)
    if not items_ok(obj):
        return fail(400, "invalid items")
    if record["trip_state"] != "open":
        return fail(400, "trip closed")
    number = app.state.next_receipt
    app.state.next_receipt += 1
    lines = [line.copy() for line in obj["items"]]
    receipt = {
        "id": number, "trip_id": trip_id, "items": lines,
        "total": sum(line["quantity"] for line in lines),
    }
    app.state.receipts[number] = receipt
    if record["receipt_enabled"]:
        integrations.send_email(
            record["email"], "Trip receipt",
            f"Trip {trip_id} receipt total: {receipt['total']}",
        )
        record["_sent_to"].add("email")
    logger.info("created receipt %d for trip %d", number, trip_id)
    return JSONResponse(status_code=201, content=receipt)


@app.get("/trips/{trip_id}/data")
async def trip_data(trip_id: int, request: Request):
    record = owned(request, trip_id)
    if record is None:
        return fail(404, "trip not found")
    associated = [
        receipt for receipt in app.state.receipts.values()
        if receipt["trip_id"] == trip_id
    ]
    return {
        "trip": display(record),
        "receipts": associated,
        "sent_to": sorted(record["_sent_to"]),
    }
