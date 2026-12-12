import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
kit_batches = {}
subscription_counter = 0
batch_counter = 0
allowed_interests = frozenset(("design", "science", "culture"))


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Signup(InputModel):
    email: str
    name: str
    interests: list[str]
    delivery_note: str | None = None
    sample_credit: int = 0


class Changes(InputModel):
    email: str | None = None
    name: str | None = None
    interests: list[str] | None = None
    delivery_note: str | None = None
    sample_credit: int | None = None


class KitLine(InputModel):
    name: str
    quantity: int = Field(gt=0)


class KitOrder(InputModel):
    items: list[KitLine] = Field(min_length=1)


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


def require_record(record_id, user_id):
    record = records.get(record_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(404, "not found")
    return record


def check_interests(values):
    if any(value not in allowed_interests for value in values):
        raise HTTPException(400, "interests must be one of: design, science, culture")


@app.post("/subscriptions", status_code=201)
def signup(body: Signup, user_id: str = Header(..., alias="X-User-Id")):
    global subscription_counter
    check_interests(body.interests)
    subscription_counter += 1
    identifier = subscription_counter
    record = {"id": identifier, "user_id": user_id, **body.model_dump()}
    records[identifier] = record
    integrations.send_email(record["email"], "Welcome to the newsletter", "Your subscription is ready.")
    integrations.track("subscription_created", {"subscription_id": identifier})
    logger.info("subscription_created id=%s", identifier)
    return {"id": identifier}


@app.get("/subscriptions/{record_id}")
def detail(record_id: int, user_id: str = Header(..., alias="X-User-Id")):
    return require_record(record_id, user_id).copy()


@app.patch("/subscriptions/{record_id}")
def edit(record_id: int, body: Changes, user_id: str = Header(..., alias="X-User-Id")):
    record = require_record(record_id, user_id)
    changes = body.model_dump(exclude_unset=True)
    if any(changes.get(field) is None for field in ("email", "name", "interests", "sample_credit") if field in changes):
        raise HTTPException(422, "invalid request")
    if "interests" in changes:
        check_interests(changes["interests"])
    record.update(changes)
    logger.info("subscription_updated id=%s", record_id)
    return record.copy()


@app.post("/subscriptions/{record_id}/kit-batches", status_code=201)
def order_kits(record_id: int, body: KitOrder, user_id: str = Header(..., alias="X-User-Id")):
    global batch_counter
    require_record(record_id, user_id)
    if record_id in kit_batches:
        raise HTTPException(409, "kit batch already exists")
    batch_counter += 1
    lines = [line.model_dump() for line in body.items]
    batch = {
        "id": batch_counter,
        "subscription_id": record_id,
        "items": lines,
        "total": sum(line["quantity"] for line in lines),
    }
    kit_batches[record_id] = batch
    integrations.track("kit_batch_created", {"batch_id": batch_counter, "total": batch["total"]})
    logger.info("kit_batch_created id=%s", batch_counter)
    return batch.copy()


@app.get("/subscriptions/{record_id}/my-data")
def data_report(record_id: int, user_id: str = Header(..., alias="X-User-Id")):
    record = require_record(record_id, user_id)
    saved_batches = [kit_batches[record_id].copy()] if record_id in kit_batches else []
    return {
        "subscription": record.copy(),
        "kit_batches": saved_batches,
        "destinations": ["email", "analytics"],
    }
