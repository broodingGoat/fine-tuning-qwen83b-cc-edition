import logging

from fastapi import FastAPI, HTTPException, Request

import integrations

app = FastAPI()
log = logging.getLogger("app")
trips = {}
supplies = {}
next_trip = 1
next_request = 1

TRIP_FIELDS = {
    "rider_name": str,
    "pickup": str,
    "dropoff": str,
    "receipt_email": (str, type(None)),
    "tip_cents": int,
}
PATCH_FIELDS = set(TRIP_FIELDS) | {"status"}


def fail(code, message):
    raise HTTPException(status_code=code, detail=message)


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(400, "Invalid JSON")
    if not isinstance(value, dict):
        fail(400, "Expected a JSON object")
    return value


def valid(value, expected):
    if expected is int:
        return type(value) is int
    if expected is str:
        return type(value) is str
    return value is None or type(value) is str


def check_fields(data, allowed, required=()):
    if any(field not in data for field in required):
        fail(400, "Missing required field")
    if any(field not in allowed for field in data):
        fail(400, "Unknown field")
    for field, value in data.items():
        if field == "status":
            if type(value) is not str:
                fail(400, "Invalid status")
            if value not in ("open", "finalized"):
                fail(400, "status must be one of: open, finalized")
        elif not valid(value, TRIP_FIELDS[field]):
            fail(400, "Invalid field type")


def owner(request):
    user_id = request.headers.get("X-User-Id")
    if not user_id:
        fail(400, "Missing user ID")
    return user_id


def find(trip_id, user_id):
    trip = trips.get(trip_id)
    if trip is None or trip["user_id"] != user_id:
        fail(404, "Trip not found")
    return trip


@app.post("/trips", status_code=201)
async def create_trip(request: Request):
    global next_trip
    user_id = owner(request)
    data = await body_dict(request)
    check_fields(data, TRIP_FIELDS, ("rider_name", "pickup", "dropoff"))
    trip_id = next_trip
    next_trip += 1
    trips[trip_id] = {
        "trip_id": trip_id,
        "user_id": user_id,
        "rider_name": data["rider_name"],
        "pickup": data["pickup"],
        "dropoff": data["dropoff"],
        "receipt_email": data.get("receipt_email"),
        "tip_cents": data.get("tip_cents", 0),
        "status": "open",
    }
    supplies[trip_id] = []
    log.info("trip created id=%s", trip_id)
    return {"trip_id": trip_id}


@app.get("/trips/{trip_id}")
def get_trip(trip_id: int, request: Request):
    return dict(find(trip_id, owner(request)))


@app.patch("/trips/{trip_id}")
async def update_trip(trip_id: int, request: Request):
    trip = find(trip_id, owner(request))
    data = await body_dict(request)
    check_fields(data, PATCH_FIELDS)
    if trip["status"] == "finalized" and any(
        trip.get(key) != value for key, value in data.items()
    ):
        # Bug: this diagnostic exposes a saved address.
        fail(400, f"Finalized trip cannot be changed: {trip['receipt_email']}")
    trip.update(data)
    log.info("trip updated id=%s", trip_id)
    return dict(trip)


@app.post("/trips/{trip_id}/supplies", status_code=201)
async def create_supplies(trip_id: int, request: Request):
    global next_request
    trip = find(trip_id, owner(request))
    data = await body_dict(request)
    if set(data) != {"items", "email_copy"}:
        fail(400, "Invalid supply request")
    items = data["items"]
    if not isinstance(items, list) or not items:
        fail(400, "Items must be a nonempty list")
    if type(data["email_copy"]) is not bool:
        fail(400, "Invalid email_copy")
    for item in items:
        if (
            not isinstance(item, dict)
            or set(item) != {"description", "quantity"}
            or type(item["description"]) is not str
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
        ):
            fail(400, "Invalid item")
    if data["email_copy"] and trip["receipt_email"] is None:
        fail(400, "Receipt email required")
    total = sum(item["quantity"] for item in items)
    result = {
        "request_id": next_request,
        "trip_id": trip_id,
        "items": [dict(item) for item in items],
        "email_copy": data["email_copy"],
        "total": total,
    }
    next_request += 1
    supplies[trip_id].append(result)
    if result["email_copy"]:
        integrations.send_email(
            trip["receipt_email"], "Supply request", f"Total: {total}"
        )
    log.info("supply request created id=%s trip=%s", result["request_id"], trip_id)
    return dict(result)


@app.get("/trips/{trip_id}/my-data")
def my_data(trip_id: int, request: Request):
    trip = find(trip_id, owner(request))
    requests = supplies[trip_id]
    return {
        "trip": dict(trip),
        "supply_requests": [dict(row) for row in requests],
        "sent_to": ["email"] if any(row["email_copy"] for row in requests) else [],
    }
