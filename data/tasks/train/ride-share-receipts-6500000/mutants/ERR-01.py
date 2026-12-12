import logging
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

app = FastAPI()
app.state.receipts = {}
app.state.trips = {}
app.state.next_receipt = 1
app.state.next_trip = 1
log = logging.getLogger("app")


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"detail": "invalid input"})


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


def user(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        fail(422, "missing user")
    return x_user_id


class ReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rider_name: StrictStr
    email: StrictStr
    stops: list[StrictStr] = Field(default_factory=list)
    emailed: StrictBool = True


class ReceiptUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rider_name: StrictStr | None = None
    email: StrictStr | None = None
    stops: list[StrictStr] | None = None
    emailed: StrictBool | None = None


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: StrictStr
    quantity: Annotated[StrictInt, Field(gt=0)]
    unit_price: Annotated[StrictInt, Field(ge=0)]


class TripInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pickup: StrictStr
    dropoff: StrictStr
    fare_type: StrictStr
    items: list[Item]


def owned(receipt_id, caller):
    record = app.state.receipts.get(receipt_id)
    if record is None or record["owner"] != caller:
        fail(404, "not found")
    return record


def public_receipt(record):
    return {key: value for key, value in record.items() if key != "owner"}


@app.post("/receipts")
def create_receipt(body: ReceiptInput, caller: str = Depends(user)):
    rid = app.state.next_receipt
    app.state.next_receipt += 1
    app.state.receipts[rid] = {
        "id": rid, **body.model_dump(), "status": "open", "owner": caller
    }
    app.state.trips[rid] = {}
    log.info("receipt created id=%s", rid)
    return {"id": rid}


@app.get("/receipts/{receipt_id}")
def get_receipt(receipt_id: int, caller: str = Depends(user)):
    return public_receipt(owned(receipt_id, caller))


@app.put("/receipts/{receipt_id}")
def update_receipt(receipt_id: int, body: ReceiptUpdate, caller: str = Depends(user)):
    record = owned(receipt_id, caller)
    if record["status"] == "closed":
        fail(409, f"receipt for {record['rider_name']} ({record['email']}) is closed")
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        fail(422, "invalid input")
    record.update(changes)
    log.info("receipt updated id=%s", receipt_id)
    return public_receipt(record)


@app.post("/receipts/{receipt_id}/trips")
def create_trip(receipt_id: int, body: TripInput, caller: str = Depends(user)):
    record = owned(receipt_id, caller)
    if body.fare_type not in ("standard", "business"):
        fail(422, "invalid fare_type")
    if not body.items:
        fail(422, "invalid items")
    tid = app.state.next_trip
    app.state.next_trip += 1
    data = body.model_dump()
    total = sum(item["quantity"] * item["unit_price"] for item in data["items"])
    app.state.trips[receipt_id][tid] = {"trip_id": tid, **data, "total": total}
    record["status"] = "closed"
    log.info("trip created id=%s receipt=%s", tid, receipt_id)
    return {"trip_id": tid, "total": total}


@app.get("/receipts/{receipt_id}/trips")
def list_trips(receipt_id: int, caller: str = Depends(user)):
    owned(receipt_id, caller)
    return {"trips": list(app.state.trips[receipt_id].values())}


@app.get("/receipts/{receipt_id}/trips/{trip_id}")
def get_trip(receipt_id: int, trip_id: int, caller: str = Depends(user)):
    owned(receipt_id, caller)
    result = app.state.trips[receipt_id].get(trip_id)
    if result is None:
        fail(404, "not found")
    return result
