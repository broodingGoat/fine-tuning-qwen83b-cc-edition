import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
log = logging.getLogger("app")
trips = {}
owners = {}
batches = {}
sent = {}
next_trip = 1
next_batch = 1


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_text(value):
    return isinstance(value, str) and bool(value.strip())


def valid_money(value):
    return type(value) is int and value >= 0


def trip_for(trip_id, user):
    if not user:
        return None, fail(422, "X-User-Id is required")
    trip = trips.get(trip_id)
    if trip is None or owners.get(trip_id) != user:
        return None, fail(404, "Trip not found")
    return trip, None


def validate_fields(body, creating=False):
    if body is None:
        return fail(422, "Expected a JSON object")
    allowed = {
        "rider_name", "pickup_location", "dropoff_location",
        "fare_cents", "status",
    }
    if any(key not in allowed for key in body):
        return fail(422, "Unknown trip field")
    if creating and (
        "rider_name" not in body or "pickup_location" not in body
        or "status" in body
    ):
        return fail(422, "Trip fields are missing or invalid")
    for name in ("rider_name", "pickup_location"):
        if name in body and not valid_text(body[name]):
            return fail(422, "Trip fields are missing or invalid")
    if "dropoff_location" in body and (
        body["dropoff_location"] is not None
        and not isinstance(body["dropoff_location"], str)
    ):
        return fail(422, "Trip fields are missing or invalid")
    if "fare_cents" in body and not valid_money(body["fare_cents"]):
        return fail(422, "Trip fields are missing or invalid")
    if "status" in body:
        if not isinstance(body["status"], str):
            return fail(422, "Trip fields are missing or invalid")
        if body["status"] not in ("open", "closed"):
            return fail(400, "status must be one of: open, closed")
    return None


@app.post("/trips")
async def create_trip(request: Request, x_user_id: str = Header(None)):
    global next_trip
    if not x_user_id:
        return fail(422, "X-User-Id is required")
    body = await body_dict(request)
    error = validate_fields(body, creating=True)
    if error:
        return error
    trip_id = next_trip
    next_trip += 1
    trip = {
        "id": trip_id,
        "rider_name": body["rider_name"],
        "pickup_location": body["pickup_location"],
        "dropoff_location": body.get("dropoff_location"),
        "fare_cents": body.get("fare_cents", 0),
        "status": "open",
    }
    trips[trip_id] = trip
    owners[trip_id] = x_user_id
    batches[trip_id] = []
    sent[trip_id] = set()
    log.info("trip_created id=%s", trip_id)
    return {"id": trip_id}


@app.get("/trips/{trip_id}")
async def get_trip(trip_id: int, x_user_id: str = Header(None)):
    trip, error = trip_for(trip_id, x_user_id)
    return error if error else dict(trip)


@app.patch("/trips/{trip_id}")
async def update_trip(trip_id: int, request: Request, x_user_id: str = Header(None)):
    trip, error = trip_for(trip_id, x_user_id)
    if error:
        return error
    body = await body_dict(request)
    validation = validate_fields(body)
    if validation:
        return validation
    if trip["status"] == "closed":
        return fail(409, f"Cannot change closed trip for {trip['rider_name']}")
    trip.update(body)
    log.info("trip_updated id=%s", trip_id)
    return dict(trip)


@app.post("/trips/{trip_id}/kit-batches")
async def add_batch(trip_id: int, request: Request, x_user_id: str = Header(None)):
    global next_batch
    trip, error = trip_for(trip_id, x_user_id)
    if error:
        return error
    body = await body_dict(request)
    if (
        body is None
        or set(body) != {"receipt_email", "items"}
        or not valid_text(body.get("receipt_email"))
        or not isinstance(body.get("items"), list)
        or not body["items"]
    ):
        return fail(422, "Invalid kit batch")
    for item in body["items"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"kit_code", "quantity"}
            or item.get("kit_code") not in ("water", "snack")
            or type(item.get("quantity")) is not int
            or item["quantity"] <= 0
        ):
            return fail(422, "Invalid kit batch")
    if trip["status"] == "closed":
        return fail(409, "Trip is closed")
    batch = {
        "id": next_batch, "trip_id": trip_id,
        "receipt_email": body["receipt_email"],
        "items": [dict(item) for item in body["items"]],
        "total_quantity": sum(item["quantity"] for item in body["items"]),
    }
    next_batch += 1
    batches[trip_id].append(batch)
    integrations.send_email(
        batch["receipt_email"], "Trip kit batch receipt",
        f"Trip {trip_id}: {batch['total_quantity']} kits",
    )
    sent[trip_id].add("email")
    log.info("kit_batch_created trip_id=%s batch_id=%s", trip_id, batch["id"])
    return batch


@app.get("/trips/{trip_id}/my-data")
async def my_data(trip_id: int, x_user_id: str = Header(None)):
    trip, error = trip_for(trip_id, x_user_id)
    if error:
        return error
    return {
        "trip": dict(trip),
        "kit_batches": [dict(batch) for batch in batches[trip_id]],
        "sent_to": sorted(sent[trip_id]),
    }
