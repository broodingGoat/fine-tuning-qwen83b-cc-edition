import logging
from itertools import count
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError


app = FastAPI()
log = logging.getLogger("app")
ids = count(1)
batch_ids = count(1)
store = {}
kit_batches = []


class ReceiptInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    rider_name: str = Field(min_length=1)
    email: str = Field(min_length=1)
    pickup: str = Field(min_length=1)
    dropoff: str | None = None
    tip_cents: int = Field(default=0, ge=0)


class ReceiptChange(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    rider_name: str = Field(default="", min_length=1)
    email: str = Field(default="", min_length=1)
    pickup: str = Field(default="", min_length=1)
    dropoff: str | None = None
    tip_cents: int = Field(default=0, ge=0)
    status: Literal["draft", "issued"] = "draft"


class KitLine(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    code: str = Field(min_length=1)
    quantity: int = Field(gt=0)


class KitBatchInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    sealed: bool
    items: list[KitLine] = Field(min_length=1)


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def parse(request, schema):
    try:
        raw = await request.json()
        if not isinstance(raw, dict):
            return None
        return schema.model_validate(raw)
    except (ValueError, ValidationError, UnicodeDecodeError):
        return None


def owner(request):
    return request.headers.get("X-User-Id")


def owned(receipt_id, request):
    entry = store.get(receipt_id)
    if entry is None or entry["owner"] != owner(request):
        return None
    return entry["record"]


@app.post("/receipts")
async def create(request: Request):
    if not owner(request):
        return fail(422, "missing caller")
    form = await parse(request, ReceiptInput)
    if form is None:
        return fail(422, "invalid receipt")
    receipt_id = next(ids)
    record = {"id": receipt_id, **form.model_dump(), "status": "draft"}
    store[receipt_id] = {"owner": owner(request), "record": record}
    log.info("created receipt %s", receipt_id)
    return JSONResponse({"id": receipt_id}, status_code=201)


@app.get("/receipts")
async def listing(request: Request):
    if not owner(request):
        return fail(422, "missing caller")
    return {
        "receipts": [
            {key: record[key] for key in ("id", "pickup", "dropoff")}
            for entry in store.values()
            if entry["owner"] == owner(request)
            for record in (entry["record"],)
        ]
    }


@app.get("/receipts/{receipt_id}")
async def detail(receipt_id: int, request: Request):
    record = owned(receipt_id, request)
    return dict(record) if record is not None else fail(404, "receipt not found")


@app.patch("/receipts/{receipt_id}")
async def patch(receipt_id: int, request: Request):
    record = owned(receipt_id, request)
    if record is None:
        return fail(404, "receipt not found")
    if record["status"] == "issued":
        return fail(400, "receipt is issued")
    try:
        raw = await request.json()
    except (ValueError, UnicodeDecodeError):
        return fail(422, "invalid receipt")
    if isinstance(raw, dict) and "status" in raw and raw["status"] not in ("draft", "issued"):
        return fail(422, "invalid status")
    try:
        change = ReceiptChange.model_validate(raw)
    except (ValidationError, ValueError):
        return fail(422, "invalid receipt")
    record.update(change.model_dump(exclude_unset=True))
    log.info("updated receipt %s", receipt_id)
    return dict(record)


@app.post("/receipts/{receipt_id}/kit-batches")
async def batch(receipt_id: int, request: Request):
    record = owned(receipt_id, request)
    if record is None:
        return fail(404, "receipt not found")
    if record["status"] == "issued":
        return fail(400, "receipt is issued")
    form = await parse(request, KitBatchInput)
    if form is None:
        return fail(422, "invalid batch")
    batch_id = next(batch_ids)
    kit_batches.append({"batch_id": batch_id, "receipt_id": receipt_id, **form.model_dump()})
    log.info("created kit batch %s for receipt %s", batch_id, receipt_id)
    return JSONResponse(
        {
            "batch_id": batch_id,
            "total_kits": sum(item.quantity for item in form.items),
            "sealed": form.sealed,
        },
        status_code=201,
    )
