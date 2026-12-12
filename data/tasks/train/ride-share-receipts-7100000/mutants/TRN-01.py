import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.trips = {}
app.state.receipts = {}
app.state.next_trip = 1
app.state.next_receipt = 1
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def trip_for(request, trip_id):
    trip = app.state.trips.get(trip_id)
    user = request.headers.get("X-User-Id")
    return trip if user and trip and trip["_owner"] == user else None


def public_trip(trip):
    return {key: value for key, value in trip.items() if not key.startswith("_")}


def valid_fields(data, creating):
    allowed = {"rider_name", "email", "trip_stops", "receipt_enabled"}
    if not creating:
        allowed.add("trip_state")
    if data is None or set(data) - allowed:
        return error(400, "invalid input")
    if creating and not {"rider_name", "email"} <= set(data):
        return error(400, "missing field")
    for field in ("rider_name", "email"):
        if field in data and type(data[field]) is not str:
            return error(400, "invalid input")
    if "trip_stops" in data and (
        type(data["trip_stops"]) is not list
        or any(type(stop) is not str for stop in data["trip_stops"])
    ):
        return error(400, "invalid input")
    if "receipt_enabled" in data and type(data["receipt_enabled"]) is not bool:
        return error(400, "invalid input")
    if "trip_state" in data:
        if type(data["trip_state"]) is not str:
            return error(400, "invalid input")
        if data["trip_state"] not in ("open", "closed"):
            return error(422, "invalid trip_state")
    return None


@app.post("/trips")
async def create_trip(request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return error(400, "missing caller")
    data = await body_dict(request)
    problem = valid_fields(data, True)
    if problem is not None:
        return problem
    trip_id = app.state.next_trip
    app.state.next_trip += 1
    app.state.trips[trip_id] = {
        "id": trip_id,
        "rider_name": data["rider_name"],
        "email": data["email"],
        "trip_stops": list(data.get("trip_stops", [])),
        "receipt_enabled": data.get("receipt_enabled", True),
        "trip_state": "open",
        "_owner": user,
        "_sent_to": [],
    }
    log.info("trip created id=%s", trip_id)
    return JSONResponse({"id": trip_id}, status_code=201)


@app.get("/trips/{trip_id}")
async def get_trip(trip_id: int, request: Request):
    trip = trip_for(request, trip_id)
    return public_trip(trip) if trip else error(404, "trip not found")


@app.patch("/trips/{trip_id}")
async def change_trip(trip_id: int, request: Request):
    trip = trip_for(request, trip_id)
    if not trip:
        return error(404, "trip not found")
    data = await body_dict(request)
    problem = valid_fields(data, False)
    if problem is not None:
        return problem
    trip.update(data)
    log.info("trip updated id=%s", trip_id)
    return public_trip(trip)


@app.post("/trips/{trip_id}/receipts")
async def create_receipt(trip_id: int, request: Request):
    trip = trip_for(request, trip_id)
    if not trip:
        return error(404, "trip not found")
    data = await body_dict(request)
    if (data is None or set(data) != {"items"}
            or type(data["items"]) is not list or not data["items"]):
        return error(400, "invalid items")
    items = data["items"]
    if any(
        type(item) is not dict
        or set(item) != {"name", "quantity"}
        or type(item["name"]) is not str
        or type(item["quantity"]) is not int
        or item["quantity"] <= 0
        for item in items
    ):
        return error(400, "invalid items")
    if trip["trip_state"] != "open":
        return error(400, "trip closed")
    receipt_id = app.state.next_receipt
    app.state.next_receipt += 1
    receipt = {
        "id": receipt_id,
        "trip_id": trip_id,
        "items": [dict(item) for item in items],
        "total": sum(item["quantity"] for item in items),
    }
    app.state.receipts[receipt_id] = receipt
    if trip["receipt_enabled"]:
        integrations.send_email(
            trip["email"], "Trip receipt",
            f"Trip {trip_id} receipt total: {receipt['total']}",
        )
        if "email" not in trip["_sent_to"]:
            trip["_sent_to"].append("email")
    log.info("receipt created id=%s trip=%s", receipt_id, trip_id)
    return JSONResponse(receipt, status_code=201)


@app.get("/trips/{trip_id}/data")
async def trip_data(trip_id: int, request: Request):
    trip = trip_for(request, trip_id)
    if not trip:
        return error(404, "trip not found")
    return {
        "trip": public_trip(trip),
        "receipts": [
            receipt for receipt in app.state.receipts.values()
            if receipt["trip_id"] == trip_id
        ],
        "sent_to": ["email"] if trip["receipt_enabled"] else [],
    }
