import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI()
logger = logging.getLogger("app")
receipts = {}
batches = {}
next_receipt_id = 1
next_batch_id = 1


class CreateReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rider_name: str
    pickup: str
    dropoff: str
    email: str | None = None
    tip_cents: int = 0


class ChangeReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rider_name: str = None
    pickup: str = None
    dropoff: str = None
    email: str | None = None
    tip_cents: int = None
    status: Literal["open", "closed"] = None


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: str
    quantity: int = Field(gt=0)


class CreateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    items: list[Item] = Field(min_length=1)
    confirmed: bool


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    for problem in exc.errors():
        if problem.get("loc", ())[-1:] == ("status",):
            return JSONResponse(status_code=422, content={"error": "invalid status"})
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(422, "missing user header")
    return x_user_id


def get_receipt(receipt_id, user):
    entry = receipts.get(receipt_id)
    if entry is None or entry["owner"] != user:
        raise HTTPException(404, "not found")
    return entry["data"]


@app.post("/receipts")
def create_receipt(body: CreateReceipt, x_user_id: str | None = Header(default=None)):
    global next_receipt_id
    user = caller(x_user_id)
    rid = next_receipt_id
    next_receipt_id += 1
    receipts[rid] = {
        "owner": user,
        "data": {"id": rid, **body.model_dump(), "status": "open"},
    }
    logger.info("receipt created id=%s", rid)
    return {"id": rid}


@app.get("/receipts/{receipt_id}")
def receipt_detail(receipt_id: int, x_user_id: str | None = Header(default=None)):
    return get_receipt(receipt_id, caller(x_user_id)).copy()


@app.put("/receipts/{receipt_id}")
def update_receipt(
    receipt_id: int, body: ChangeReceipt, x_user_id: str | None = Header(default=None)
):
    data = get_receipt(receipt_id, caller(x_user_id))
    changes = body.model_dump(exclude_unset=True)
    if changes and data["status"] == "closed":
        raise HTTPException(400, "receipt is closed")
    data.update(changes)
    logger.info("receipt updated id=%s", receipt_id)
    return data.copy()


@app.post("/receipts/{receipt_id}/kit-batches")
def create_batch(
    receipt_id: int, body: CreateBatch, x_user_id: str | None = Header(default=None)
):
    global next_batch_id
    data = get_receipt(receipt_id, caller(x_user_id))
    if data["status"] == "closed":
        # The diagnostic includes values from the saved receipt.
        raise HTTPException(
            400,
            f"receipt is closed for {data['rider_name']} ({data['email']})",
        )
    bid = next_batch_id
    next_batch_id += 1
    batch = {
        "id": bid,
        "receipt_id": receipt_id,
        "items": [item.model_dump() for item in body.items],
        "confirmed": body.confirmed,
        "total": sum(item.quantity for item in body.items),
    }
    batches[bid] = batch
    logger.info("kit batch created id=%s receipt_id=%s", bid, receipt_id)
    return batch.copy()


@app.get("/receipts/{receipt_id}/kit-batches/{batch_id}")
def batch_detail(
    receipt_id: int, batch_id: int, x_user_id: str | None = Header(default=None)
):
    get_receipt(receipt_id, caller(x_user_id))
    batch = batches.get(batch_id)
    if batch is None or batch["receipt_id"] != receipt_id:
        raise HTTPException(404, "not found")
    return batch.copy()
