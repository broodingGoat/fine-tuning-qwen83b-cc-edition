import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.receipts = {}
app.state.trips = {}
app.state.next_receipt = 1
app.state.next_trip = 1
logger = logging.getLogger("app")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail": "invalid input"}, status_code=422)


def reject(code, message):
    raise HTTPException(status_code=code, detail=message)


def caller(header):
    if not header:
        reject(422, "missing user")
    return header


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        reject(422, "invalid input")
    if not isinstance(value, dict):
        reject(422, "invalid input")
    return value


def check_fields(data, required, optional=()):
    if not set(required).issubset(data) or set(data) - set(required) - set(optional):
        reject(422, "invalid input")


def is_string(value):
    return isinstance(value, str)


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def receipt_fields(data):
    for name in ("rider_name", "email"):
        if name in data and not is_string(data[name]):
            reject(422, "invalid input")
    if "stops" in data and (
        not isinstance(data["stops"], list)
        or any(not is_string(stop) for stop in data["stops"])
    ):
        reject(422, "invalid input")
    if "emailed" in data and type(data["emailed"]) is not bool:
        reject(422, "invalid input")


def find(receipt_id, header):
    owner = caller(header)
    rec = app.state.receipts.get(receipt_id)
    if rec is None or rec["owner"] != owner:
        reject(404, "not found")
    return rec


def visible(rec):
    return dict((key, value) for key, value in rec.items() if key != "owner")


@app.post("/receipts")
async def new_receipt(request: Request, x_user_id: str | None = Header(default=None)):
    who = caller(x_user_id)
    data = await object_body(request)
    check_fields(data, ("rider_name", "email"), ("stops", "emailed"))
    receipt_fields(data)
    rid = app.state.next_receipt
    app.state.next_receipt += 1
    app.state.receipts[rid] = {
        "id": rid,
        "rider_name": data["rider_name"],
        "email": data["email"],
        "stops": list(data.get("stops", [])),
        "emailed": data.get("emailed", True),
        "status": "open",
        "owner": who,
    }
    app.state.trips[rid] = {}
    logger.info("created receipt %s", rid)
    return {"id": rid}


@app.get("/receipts/{receipt_id}")
def read_receipt(receipt_id: int, x_user_id: str | None = Header(default=None)):
    return visible(find(receipt_id, x_user_id))


@app.put("/receipts/{receipt_id}")
async def edit_receipt(
    receipt_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    rec = find(receipt_id, x_user_id)
    data = await object_body(request)
    check_fields(data, (), ("rider_name", "email", "stops", "emailed"))
    receipt_fields(data)
    if rec["status"] == "closed":
        reject(409, "receipt is closed")
    rec.update(data)
    logger.info("updated receipt %s", receipt_id)
    return visible(rec)


def checked_trip(data):
    check_fields(data, ("pickup", "dropoff", "fare_type", "items"))
    if not is_string(data["pickup"]) or not is_string(data["dropoff"]):
        reject(422, "invalid input")
    if not is_string(data["fare_type"]) or data["fare_type"] not in (
        "standard", "business"
    ):
        reject(422, "invalid fare_type")
    items = data["items"]
    if not isinstance(items, list) or not items:
        reject(422, "invalid items")
    for item in items:
        if not isinstance(item, dict):
            reject(422, "invalid items")
        check_fields(item, ("code", "quantity", "unit_price"))
        if (
            not is_string(item["code"])
            or not is_int(item["quantity"])
            or item["quantity"] <= 0
            or not is_int(item["unit_price"])
            or item["unit_price"] < 0
        ):
            reject(422, "invalid items")


@app.post("/receipts/{receipt_id}/trips")
async def add_trip(
    receipt_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    rec = find(receipt_id, x_user_id)
    data = await object_body(request)
    checked_trip(data)
    tid = app.state.next_trip
    app.state.next_trip += 1
    total = sum(part["quantity"] * part["unit_price"] for part in data["items"])
    app.state.trips[receipt_id][tid] = {"trip_id": tid, **data, "total": total}
    rec["status"] = "closed"
    logger.info("created trip %s for receipt %s", tid, receipt_id)
    return {"trip_id": tid, "total": total}


@app.get("/receipts/{receipt_id}/trips")
def all_trips(receipt_id: int, x_user_id: str | None = Header(default=None)):
    find(receipt_id, x_user_id)
    return {"trips": list(app.state.trips[receipt_id].values())}


@app.get("/receipts/{receipt_id}/trips/{trip_id}")
def read_trip(
    receipt_id: int, trip_id: int, x_user_id: str | None = Header(default=None)
):
    find(receipt_id, x_user_id)
    result = app.state.trips[receipt_id].get(trip_id)
    if result is None:
        reject(404, "not found")
    return result
