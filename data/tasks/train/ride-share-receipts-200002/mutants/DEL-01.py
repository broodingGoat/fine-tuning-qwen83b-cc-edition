import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
log = logging.getLogger("app")
receipts = {}
numbers = itertools.count(1)


class ReceiptInput(BaseModel):
    rider_name: str = Field(min_length=1)
    pickup_location: str = Field(min_length=1)
    dropoff_location: str = Field(min_length=1)
    email: str = Field(min_length=1)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def server_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def owned(receipt_id, user_id):
    record = receipts.get(receipt_id)
    if (
        record is None
        or record["user_id"] != user_id
        or record.get("deleted", False)
    ):
        raise HTTPException(status_code=404, detail="Not found")
    return record


def detail(record):
    return {
        key: record[key]
        for key in (
            "id", "rider_name", "pickup_location",
            "dropoff_location", "email",
        )
    }


def summary(record):
    return {
        key: record[key]
        for key in (
            "id", "rider_name", "pickup_location", "dropoff_location"
        )
    }


@app.post("/receipts")
def create_receipt(
    body: ReceiptInput,
    user_id: str = Header(min_length=1, alias="X-User-Id"),
):
    receipt_id = next(numbers)
    record = {
        "id": receipt_id,
        "user_id": user_id,
        "deleted": False,
        **body.dict(),
    }
    receipts[receipt_id] = record
    log.info("receipt created id=%s", receipt_id)
    return detail(record)


@app.get("/receipts")
def list_receipts(user_id: str = Header(min_length=1, alias="X-User-Id")):
    log.info("receipt history listed")
    return {
        "receipts": [
            summary(record)
            for record in receipts.values()
            if record["user_id"] == user_id and not record["deleted"]
        ]
    }


@app.get("/receipts/{receipt_id}")
def get_receipt(
    receipt_id: int,
    user_id: str = Header(min_length=1, alias="X-User-Id"),
):
    record = owned(receipt_id, user_id)
    log.info("receipt viewed id=%s", receipt_id)
    return detail(record)


@app.delete("/receipts/{receipt_id}")
def delete_receipt(
    receipt_id: int,
    user_id: str = Header(min_length=1, alias="X-User-Id"),
):
    record = owned(receipt_id, user_id)
    record["deleted"] = True
    log.info("receipt deleted id=%s", receipt_id)
    return {"deleted": True}


@app.get("/admin/receipts")
def admin_receipts():
    log.info("admin receipts listed")
    return {
        "receipts": [
            {"user_id": record["user_id"], **detail(record)}
            for record in receipts.values()
        ]
    }
