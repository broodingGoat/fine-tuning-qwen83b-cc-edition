import logging
from itertools import count

from fastapi import FastAPI, HTTPException, Request

import integrations

app = FastAPI()
logger = logging.getLogger("app")
trip_numbers = count(1)
request_numbers = count(1)
records = {}
requests_by_trip = {}

TEXT_FIELDS = ("rider_name", "pickup", "dropoff")
EDITABLE = set(TEXT_FIELDS) | {"receipt_email", "tip_cents", "status"}


def error(status, text):
    raise HTTPException(status_code=status, detail=text)


async def read_object(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        error(400, "Invalid JSON")
    if type(result) is not dict:
        error(400, "Expected an object")
    return result


def identity(request):
    value = request.headers.get("X-User-Id")
    if not value:
        error(400, "Missing user ID")
    return value


def lookup(number, request):
    row = records.get(number)
    if row is None or row["user_id"] != identity(request):
        error(404, "Trip not found")
    return row


def check_edits(changes, creating=False):
    allowed = EDITABLE - ({"status"} if creating else set())
    if not set(changes) <= allowed:
        error(400, "Unknown field")
    if creating and not set(TEXT_FIELDS) <= set(changes):
        error(400, "Missing required field")
    for name in TEXT_FIELDS:
        if name in changes and type(changes[name]) is not str:
            error(400, "Invalid text field")
    if "receipt_email" in changes and (
        changes["receipt_email"] is not None
        and type(changes["receipt_email"]) is not str
    ):
        error(400, "Invalid receipt email")
    if "tip_cents" in changes and type(changes["tip_cents"]) is not int:
        error(400, "Invalid tip")
    if "status" in changes:
        if type(changes["status"]) is not str:
            error(400, "Invalid status")
        if changes["status"] not in ("open", "finalized"):
            error(400, "status must be one of: open, finalized")


def check_supply(body):
    if set(body) != {"items", "email_copy"}:
        error(400, "Invalid supply request")
    if type(body["email_copy"]) is not bool:
        error(400, "Invalid email_copy")
    items = body["items"]
    if type(items) is not list or len(items) == 0:
        error(400, "Items must be a nonempty list")
    for line in items:
        if type(line) is not dict or set(line) != {"description", "quantity"}:
            error(400, "Invalid item")
        if type(line["description"]) is not str:
            error(400, "Invalid item")
        if type(line["quantity"]) is not int or line["quantity"] < 1:
            error(400, "Invalid item")


@app.post("/trips", status_code=201)
async def new_trip(request: Request):
    data = await read_object(request)
    user_id = identity(request)
    check_edits(data, creating=True)
    number = next(trip_numbers)
    record = dict(
        trip_id=number,
        user_id=user_id,
        rider_name=data["rider_name"],
        pickup=data["pickup"],
        dropoff=data["dropoff"],
        receipt_email=data.get("receipt_email"),
        tip_cents=data.get("tip_cents", 0),
        status="open",
    )
    records[number] = record
    requests_by_trip[number] = []
    logger.info("created trip %s", number)
    return {"trip_id": number}


@app.get("/trips/{trip_id}")
def trip_detail(trip_id: int, request: Request):
    return lookup(trip_id, request).copy()


@app.patch("/trips/{trip_id}")
async def edit_trip(trip_id: int, request: Request):
    row = lookup(trip_id, request)
    changes = await read_object(request)
    check_edits(changes)
    if row["status"] == "finalized" and any(
        row.get(name) != value for name, value in changes.items()
    ):
        error(400, "Finalized trip cannot be changed")
    row.update(changes)
    logger.info("updated trip %s", trip_id)
    return row.copy()


@app.post("/trips/{trip_id}/supplies", status_code=201)
async def add_supply_request(trip_id: int, request: Request):
    trip = lookup(trip_id, request)
    data = await read_object(request)
    check_supply(data)
    if data["email_copy"] and trip["receipt_email"] is None:
        error(400, "Receipt email required")
    total = sum(line["quantity"] for line in data["items"])
    result = {
        "request_id": next(request_numbers),
        "trip_id": trip_id,
        "items": [line.copy() for line in data["items"]],
        "email_copy": data["email_copy"],
        "total": total,
    }
    requests_by_trip[trip_id].append(result)
    if data["email_copy"]:
        integrations.send_email(
            to=trip["receipt_email"],
            subject="Supply request",
            body="Total: " + str(total),
        )
    logger.info("created supply request %s", result["request_id"])
    return result.copy()


@app.get("/trips/{trip_id}/my-data")
def trip_data(trip_id: int, request: Request):
    trip = lookup(trip_id, request)
    children = requests_by_trip[trip_id]
    destinations = sorted(
        {"email" for child in children if child["email_copy"]}
    )
    return {
        "trip": trip.copy(),
        "supply_requests": [child.copy() for child in children],
        "sent_to": destinations,
    }
