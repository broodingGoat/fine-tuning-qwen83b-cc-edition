import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")

receipts = {}
shares = {}


class NewReceipt(BaseModel):
    rider_name: str = Field(min_length=1)
    pickup: str = Field(min_length=1)
    dropoff: str = Field(min_length=1)
    email: str = Field(min_length=1)


class NewShare(BaseModel):
    viewer_user_id: str = Field(min_length=1)


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def unavailable(receipt=None):
    if receipt is not None:
        raise HTTPException(
            status_code=404,
            detail=f"Receipt belongs to {receipt['owner']}",
        )
    raise HTTPException(status_code=404, detail="Receipt not found")


def owned(receipt_id, user_id):
    receipt = receipts.get(receipt_id)
    if receipt is None or receipt["owner"] != user_id:
        unavailable(receipt)
    return receipt


def full(receipt):
    return {key: receipt[key] for key in
            ("receipt_id", "rider_name", "pickup", "dropoff", "email")}


def summary(receipt):
    return {key: receipt[key] for key in
            ("receipt_id", "rider_name", "pickup", "dropoff")}


@app.post("/receipts")
def create(body: NewReceipt, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    receipt_id = uuid.uuid4().hex
    receipts[receipt_id] = {
        "receipt_id": receipt_id,
        "owner": user_id,
        **body.model_dump(),
    }
    logger.info("receipt_created id=%s", receipt_id)
    return {"receipt_id": receipt_id}


@app.get("/receipts")
def list_owned(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {"receipts": [full(row) for row in receipts.values()
                         if row["owner"] == user_id]}


@app.get("/receipts/{receipt_id}")
def read_owned(receipt_id: str, x_user_id: str | None = Header(default=None)):
    return full(owned(receipt_id, caller(x_user_id)))


@app.post("/receipts/{receipt_id}/shares")
def grant(receipt_id: str, body: NewShare,
          x_user_id: str | None = Header(default=None)):
    owned(receipt_id, caller(x_user_id))
    shares.setdefault(receipt_id, set()).add(body.viewer_user_id)
    logger.info("receipt_shared id=%s", receipt_id)
    return {"receipt_id": receipt_id, "viewer_user_id": body.viewer_user_id}


@app.get("/shared-receipts")
def list_shared(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {"receipts": [summary(row) for receipt_id, row in receipts.items()
                         if user_id in shares.get(receipt_id, set())]}


@app.get("/shared-receipts/{receipt_id}")
def read_shared(receipt_id: str, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    row = receipts.get(receipt_id)
    if row is None or user_id not in shares.get(receipt_id, set()):
        unavailable(row)
    return summary(row)


@app.delete("/receipts/{receipt_id}")
def delete(receipt_id: str, x_user_id: str | None = Header(default=None)):
    owned(receipt_id, caller(x_user_id))
    del receipts[receipt_id]
    shares.pop(receipt_id, None)
    logger.info("receipt_deleted id=%s", receipt_id)
    return {"deleted": True}


@app.get("/admin/receipts")
def inventory():
    return {"receipts": [full(row) for row in receipts.values()]}
