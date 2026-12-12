import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")


class TripBook:
    def __init__(self):
        self.records = {}
        self.owners = {}
        self.kits = {}
        self.next_trip = 1
        self.next_batch = 1

    def owned(self, trip_id, user_id):
        record = self.records.get(trip_id)
        if record is None or self.owners.get(trip_id) != user_id:
            fail(404, "trip not found")
        return record

    def total(self, trip_id):
        return sum(
            item["quantity"]
            for batch in self.kits.get(trip_id, [])
            for item in batch["items"]
        )


book = TripBook()


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


@app.exception_handler(HTTPException)
async def handle_http(request, exc):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def handle_validation(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=422)


async def object_body(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        fail(422, "invalid request")
    if not isinstance(data, dict):
        fail(422, "invalid request")
    return data


def check_fields(data, allowed, required=()):
    if any(key not in data for key in required):
        fail(422, "invalid request")
    if any(key not in allowed for key in data):
        fail(422, "invalid request")
    for key, value in data.items():
        expected = bool if key == "receipt_ready" else str
        if type(value) is not expected:
            fail(422, "invalid request")


@app.post("/trips")
async def create_trip(request: Request, x_user_id: str = Header()):
    data = await object_body(request)
    check_fields(
        data,
        {"rider_name", "pickup", "dropoff", "email", "receipt_ready"},
        {"rider_name", "pickup", "dropoff"},
    )
    trip_id = book.next_trip
    book.next_trip += 1
    record = {
        "id": trip_id,
        "rider_name": data["rider_name"],
        "pickup": data["pickup"],
        "dropoff": data["dropoff"],
        "email": data.get("email", ""),
        "receipt_ready": data.get("receipt_ready", False),
        "status": "open",
    }
    book.records[trip_id] = record
    book.owners[trip_id] = x_user_id
    book.kits[trip_id] = []
    log.info("trip created id=%s", trip_id)
    return {"id": trip_id}


@app.get("/trips/{trip_id}")
def get_trip(trip_id: int, x_user_id: str = Header()):
    record = book.owned(trip_id, x_user_id)
    log.info("trip viewed id=%s", trip_id)
    return record.copy()


@app.put("/trips/{trip_id}")
async def update_trip(trip_id: int, request: Request, x_user_id: str = Header()):
    record = book.owned(trip_id, x_user_id)
    data = await object_body(request)
    check_fields(
        data,
        {"rider_name", "pickup", "dropoff", "email", "receipt_ready", "status"},
    )
    if record["status"] == "closed":
        fail(400, "trip is closed")
    if data.get("status", "open") not in ("open", "closed"):
        fail(422, "invalid status")
    record.update(data)
    log.info("trip updated id=%s", trip_id)
    return record.copy()


@app.post("/trips/{trip_id}/kit-batches")
async def create_batch(trip_id: int, request: Request, x_user_id: str = Header()):
    record = book.owned(trip_id, x_user_id)
    data = await object_body(request)
    if set(data) != {"items"} or not isinstance(data["items"], list) or not data["items"]:
        fail(422, "invalid request")
    for item in data["items"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"kit_code", "quantity"}
            or type(item["kit_code"]) is not str
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
        ):
            fail(422, "invalid request")
    if record["status"] == "closed":
        fail(400, "trip is closed")
    batch_id = book.next_batch
    book.next_batch += 1
    book.kits[trip_id].append({"batch_id": batch_id, "items": data["items"]})
    log.info("kit batch created id=%s trip=%s", batch_id, trip_id)
    return {
        "batch_id": batch_id,
        "trip_id": trip_id,
        "total_kits": sum(item["quantity"] for item in data["items"]),
    }


@app.get("/admin/trips")
def overview():
    log.info("trip overview viewed")
    return {
        "trips": [
            {
                "id": record["id"],
                "status": record["status"],
                "pickup": record["pickup"],
                "dropoff": record["dropoff"],
                "total_kits": book.total(trip_id),
            }
            for trip_id, record in book.records.items()
        ]
    }
