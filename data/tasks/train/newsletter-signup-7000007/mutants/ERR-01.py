import logging

from fastapi import Body, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
subscriptions = {}
batches = {}
next_subscription_id = 1
next_batch_id = 1
FIELDS = {"email", "name", "interests", "delivery_note", "sample_credit"}
INTERESTS = {"design", "science", "culture"}
INTEREST_ERROR = "interests must be one of: design, science, culture"


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def valid_changes(body, required=False):
    if not isinstance(body, dict) or set(body) - FIELDS:
        return 422, "invalid request"
    if required and not {"email", "name", "interests"} <= body.keys():
        return 422, "invalid request"
    for field in ("email", "name"):
        if field in body and type(body[field]) is not str:
            return 422, "invalid request"
    if "delivery_note" in body and body["delivery_note"] is not None and type(body["delivery_note"]) is not str:
        return 422, "invalid request"
    if "sample_credit" in body and type(body["sample_credit"]) is not int:
        return 422, "invalid request"
    if "interests" in body:
        if not isinstance(body["interests"], list) or any(type(v) is not str for v in body["interests"]):
            return 422, "invalid request"
        if any(value not in INTERESTS for value in body["interests"]):
            return 400, INTEREST_ERROR
    return None


def owned(record_id, user_id):
    record = subscriptions.get(record_id)
    if record is None or record["user_id"] != user_id:
        return None
    return record


@app.post("/subscriptions", status_code=201)
def create_subscription(body: dict = Body(...), user_id: str = Header(..., alias="X-User-Id")):
    global next_subscription_id
    invalid = valid_changes(body, required=True)
    if invalid:
        return fail(*invalid)
    record_id = next_subscription_id
    next_subscription_id += 1
    subscriptions[record_id] = {
        "id": record_id,
        "user_id": user_id,
        "email": body["email"],
        "name": body["name"],
        "interests": list(body["interests"]),
        "delivery_note": body.get("delivery_note"),
        "sample_credit": body.get("sample_credit", 0),
    }
    integrations.send_email(body["email"], "Welcome to the newsletter", "Your subscription is ready.")
    integrations.track("subscription_created", {"subscription_id": record_id})
    log.info("subscription_created id=%s", record_id)
    return {"id": record_id}


@app.get("/subscriptions/{record_id}")
def get_subscription(record_id: int, user_id: str = Header(..., alias="X-User-Id")):
    record = owned(record_id, user_id)
    if record is None:
        return fail(404, "not found")
    return record.copy()


@app.patch("/subscriptions/{record_id}")
def update_subscription(
    record_id: int, body: dict = Body(...), user_id: str = Header(..., alias="X-User-Id")
):
    record = owned(record_id, user_id)
    if record is None:
        return fail(404, "not found")
    invalid = valid_changes(body)
    if invalid:
        return fail(*invalid)
    record.update(body)
    log.info("subscription_updated id=%s", record_id)
    return record.copy()


@app.post("/subscriptions/{record_id}/kit-batches", status_code=201)
def create_batch(
    record_id: int, body: dict = Body(...), user_id: str = Header(..., alias="X-User-Id")
):
    global next_batch_id
    record = owned(record_id, user_id)
    if record is None:
        return fail(404, "not found")
    if set(body) != {"items"} or type(body["items"]) is not list or not body["items"]:
        return fail(422, "invalid request")
    for item in body["items"]:
        if (
            type(item) is not dict
            or set(item) != {"name", "quantity"}
            or type(item["name"]) is not str
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
        ):
            return fail(422, "invalid request")
    if record_id in batches:
        return fail(409, f"kit batch already exists for {record['email']}")
    batch_id = next_batch_id
    next_batch_id += 1
    batch = {
        "id": batch_id,
        "subscription_id": record_id,
        "items": [{"name": item["name"], "quantity": item["quantity"]} for item in body["items"]],
        "total": sum(item["quantity"] for item in body["items"]),
    }
    batches[record_id] = batch
    integrations.track("kit_batch_created", {"batch_id": batch_id, "total": batch["total"]})
    log.info("kit_batch_created id=%s", batch_id)
    return batch.copy()


@app.get("/subscriptions/{record_id}/my-data")
def my_data(record_id: int, user_id: str = Header(..., alias="X-User-Id")):
    record = owned(record_id, user_id)
    if record is None:
        return fail(404, "not found")
    return {
        "subscription": record.copy(),
        "kit_batches": [batches[record_id].copy()] if record_id in batches else [],
        "destinations": ["email", "analytics"],
    }
