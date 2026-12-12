import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from integrations import send_email

app = FastAPI()
logger = logging.getLogger("app")
store = {}
sequence = {"trip": 0, "batch": 0}


def problem(code, text):
    return JSONResponse({"error": text}, status_code=code)


def number(kind):
    sequence[kind] += 1
    return sequence[kind]


async def incoming(request):
    try:
        data = await request.json()
        if isinstance(data, dict):
            return data
    except (ValueError, UnicodeError):
        pass
    return None


def check_trip(data, new):
    if data is None:
        return problem(422, "Invalid JSON object")
    permitted = (
        "rider_name", "pickup_location", "dropoff_location", "fare_cents"
    ) if new else (
        "rider_name", "pickup_location", "dropoff_location",
        "fare_cents", "status"
    )
    if any(field not in permitted for field in data):
        return problem(422, "Invalid trip field")
    if new and any(
        field not in data for field in ("rider_name", "pickup_location")
    ):
        return problem(422, "Required trip field missing")
    for field in ("rider_name", "pickup_location"):
        if field in data and (
            type(data[field]) is not str or not data[field].strip()
        ):
            return problem(422, "Invalid trip field")
    if "dropoff_location" in data and data["dropoff_location"] is not None:
        if type(data["dropoff_location"]) is not str:
            return problem(422, "Invalid trip field")
    if "fare_cents" in data and (
        type(data["fare_cents"]) is not int or data["fare_cents"] < 0
    ):
        return problem(422, "Invalid trip field")
    if "status" in data:
        if type(data["status"]) is not str:
            return problem(422, "Invalid trip field")
        if data["status"] not in ("open", "closed"):
            return problem(400, "status must be one of: open, closed")
    return None


def check_batch(data):
    if data is None or set(data) != {"receipt_email", "items"}:
        return problem(422, "Invalid batch")
    if type(data["receipt_email"]) is not str or not data["receipt_email"].strip():
        return problem(422, "Invalid batch")
    items = data["items"]
    if type(items) is not list or not items:
        return problem(422, "Invalid batch")
    for item in items:
        if type(item) is not dict or set(item) != {"kit_code", "quantity"}:
            return problem(422, "Invalid batch")
        if item["kit_code"] not in ("water", "snack"):
            return problem(422, "Invalid batch")
        if type(item["quantity"]) is not int or item["quantity"] < 1:
            return problem(422, "Invalid batch")
    return None


def find(trip_id, user):
    if not user:
        return None, problem(422, "X-User-Id is required")
    entry = store.get(trip_id)
    if entry is None or entry["user"] != user:
        return None, problem(404, "Trip not found")
    return entry, None


@app.post("/trips")
async def create(request: Request, x_user_id: str = Header(None)):
    if not x_user_id:
        return problem(422, "X-User-Id is required")
    values = await incoming(request)
    invalid = check_trip(values, True)
    if invalid:
        return invalid
    trip_id = number("trip")
    trip = dict(
        id=trip_id,
        rider_name=values["rider_name"],
        pickup_location=values["pickup_location"],
        dropoff_location=values.get("dropoff_location"),
        fare_cents=values.get("fare_cents", 0),
        status="open",
    )
    store[trip_id] = {
        "user": x_user_id, "trip": trip, "batches": [],
        "destinations": set(),
    }
    logger.info("created trip %s", trip_id)
    return {"id": trip_id}


@app.get("/trips/{trip_id}")
async def detail(trip_id: int, x_user_id: str = Header(None)):
    entry, invalid = find(trip_id, x_user_id)
    if invalid:
        return invalid
    return dict(entry["trip"])


@app.patch("/trips/{trip_id}")
async def edit(trip_id: int, request: Request, x_user_id: str = Header(None)):
    entry, invalid = find(trip_id, x_user_id)
    if invalid:
        return invalid
    changes = await incoming(request)
    invalid = check_trip(changes, False)
    if invalid:
        return invalid
    if entry["trip"]["status"] == "closed":
        return problem(409, "Trip is closed")
    entry["trip"].update(changes)
    logger.info("edited trip %s", trip_id)
    return dict(entry["trip"])


@app.post("/trips/{trip_id}/kit-batches")
async def batches(trip_id: int, request: Request, x_user_id: str = Header(None)):
    entry, invalid = find(trip_id, x_user_id)
    if invalid:
        return invalid
    values = await incoming(request)
    invalid = check_batch(values)
    if invalid:
        return invalid
    if entry["trip"]["status"] == "closed":
        return problem(409, "Trip is closed")
    record = {
        "id": number("batch"),
        "trip_id": trip_id,
        "receipt_email": values["receipt_email"],
        "items": [item.copy() for item in values["items"]],
        "total_quantity": sum(item["quantity"] for item in values["items"]),
    }
    entry["batches"].append(record)
    send_email(
        record["receipt_email"], "Trip kit batch receipt",
        f"Trip {trip_id}: {record['total_quantity']} kits",
    )
    entry["destinations"].add("email")
    logger.info("created batch %s for trip %s", record["id"], trip_id)
    return record


@app.get("/trips/{trip_id}/my-data")
async def inventory(trip_id: int, x_user_id: str = Header(None)):
    entry, invalid = find(trip_id, x_user_id)
    if invalid:
        return invalid
    return {
        "trip": dict(entry["trip"]),
        "kit_batches": [
            {**record, "items": [item.copy() for item in record["items"]]}
            for record in entry["batches"]
        ],
        "sent_to": sorted(entry["destinations"]),
    }
