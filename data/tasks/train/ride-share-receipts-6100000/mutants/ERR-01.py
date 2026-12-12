import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictStr

app = FastAPI()
logger = logging.getLogger("app")
trips = {}
owners = {}
batches = {}
next_trip_id = 1
next_batch_id = 1


class TripCreate(BaseModel):
    rider_name: StrictStr
    pickup: StrictStr
    dropoff: StrictStr
    email: StrictStr = ""
    receipt_ready: StrictBool = False


class TripPatch(BaseModel):
    rider_name: StrictStr | None = None
    pickup: StrictStr | None = None
    dropoff: StrictStr | None = None
    email: StrictStr | None = None
    receipt_ready: StrictBool | None = None
    status: StrictStr | None = None


class KitLine(BaseModel):
    kit_code: StrictStr
    quantity: int = Field(strict=True, gt=0)


class BatchCreate(BaseModel):
    items: list[KitLine] = Field(min_length=1)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def trip_for(trip_id, user_id):
    trip = trips.get(trip_id)
    if trip is None or owners.get(trip_id) != user_id:
        raise HTTPException(404, "trip not found")
    return trip


@app.post("/trips")
def create_trip(body: TripCreate, x_user_id: str = Header()):
    global next_trip_id
    trip_id = next_trip_id
    next_trip_id += 1
    trips[trip_id] = {"id": trip_id, **body.model_dump(), "status": "open"}
    owners[trip_id] = x_user_id
    batches[trip_id] = []
    logger.info("trip created id=%s", trip_id)
    return {"id": trip_id}


@app.get("/trips/{trip_id}")
def get_trip(trip_id: int, x_user_id: str = Header()):
    logger.info("trip viewed id=%s", trip_id)
    return dict(trip_for(trip_id, x_user_id))


@app.put("/trips/{trip_id}")
def update_trip(trip_id: int, body: TripPatch, x_user_id: str = Header()):
    trip = trip_for(trip_id, x_user_id)
    if trip["status"] == "closed":
        raise HTTPException(400, "trip is closed")
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(422, "invalid request")
    if "status" in changes and changes["status"] not in ("open", "closed"):
        raise HTTPException(422, "invalid status")
    trip.update(changes)
    logger.info("trip updated id=%s", trip_id)
    return dict(trip)


@app.post("/trips/{trip_id}/kit-batches")
def create_batch(trip_id: int, body: BatchCreate, x_user_id: str = Header()):
    global next_batch_id
    trip = trip_for(trip_id, x_user_id)
    if trip["status"] == "closed":
        raise HTTPException(400, f"trip is closed: {trip}")
    batch_id = next_batch_id
    next_batch_id += 1
    total = sum(line.quantity for line in body.items)
    batches[trip_id].append(
        {"batch_id": batch_id, "items": [line.model_dump() for line in body.items]}
    )
    logger.info("kit batch created id=%s trip=%s", batch_id, trip_id)
    return {"batch_id": batch_id, "trip_id": trip_id, "total_kits": total}


@app.get("/admin/trips")
def admin_trips():
    logger.info("trip overview viewed")
    return {
        "trips": [
            {
                "id": trip["id"],
                "status": trip["status"],
                "pickup": trip["pickup"],
                "dropoff": trip["dropoff"],
                "total_kits": sum(
                    line["quantity"]
                    for batch in batches.get(trip_id, [])
                    for line in batch["items"]
                ),
            }
            for trip_id, trip in trips.items()
        ]
    }
