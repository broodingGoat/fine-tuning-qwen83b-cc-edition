import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
batches = {}
sent_to = {}
next_record = 1
next_batch = 1


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def object_body(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def text(value):
    return isinstance(value, str)


def number(value):
    return type(value) is int


def owned(record_id, user_id):
    record = records.get(record_id)
    if record is None or not user_id or record["owner_user_id"] != user_id:
        return None
    return record


def valid_fields(body, allowed, required=()):
    if body is None or not set(required).issubset(body) or set(body) - set(allowed):
        return False
    for key, value in body.items():
        if key in ("legal_name", "ssn") and not text(value):
            return False
        if key == "bank_account" and value is not None and not text(value):
            return False
        if key == "kit_allowance" and not number(value):
            return False
        if key == "stage" and not text(value):
            return False
    return True


@app.post("/onboardings")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_record
    body = await object_body(request)
    if not x_user_id or not valid_fields(
        body,
        ("legal_name", "ssn", "bank_account", "kit_allowance"),
        ("legal_name", "ssn"),
    ):
        return error(400, "invalid onboarding")
    record_id = next_record
    next_record += 1
    records[record_id] = {
        "id": record_id,
        "owner_user_id": x_user_id,
        "legal_name": body["legal_name"],
        "ssn": body["ssn"],
        "bank_account": body.get("bank_account"),
        "kit_allowance": body.get("kit_allowance", 0),
        "stage": "draft",
    }
    batches[record_id] = []
    integrations.track("onboarding_created", {"onboarding_id": record_id})
    sent_to[record_id] = {"analytics"}
    log.info("created onboarding %s", record_id)
    return {"id": record_id}


@app.get("/onboardings/{record_id}")
def detail(record_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(record_id, x_user_id)
    if record is None:
        return error(404, f"onboarding not found for {x_user_id}")
    return dict(record)


@app.patch("/onboardings/{record_id}")
async def update(
    record_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    record = owned(record_id, x_user_id)
    if record is None:
        return error(404, f"onboarding not found for {x_user_id}")
    body = await object_body(request)
    if not valid_fields(
        body, ("legal_name", "ssn", "bank_account", "kit_allowance", "stage")
    ):
        return error(400, "invalid onboarding update")
    if "stage" in body and body["stage"] not in ("draft", "submitted"):
        return error(400, "stage must be one of: draft, submitted")
    record.update(body)
    log.info("updated onboarding %s", record_id)
    return dict(record)


@app.post("/onboardings/{record_id}/kit-batches")
async def create_batch(
    record_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    global next_batch
    record = owned(record_id, x_user_id)
    if record is None:
        return error(404, f"onboarding not found for {x_user_id}")
    body = await object_body(request)
    if (
        body is None
        or set(body) != {"delivery_address", "fulfillment_method", "items"}
        or not text(body["delivery_address"])
        or not text(body["fulfillment_method"])
        or not isinstance(body["items"], list)
        or not body["items"]
    ):
        return error(400, "invalid kit batch")
    if body["fulfillment_method"] not in ("desk", "courier"):
        return error(400, "fulfillment_method must be one of: desk, courier")
    for item in body["items"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"kit_code", "quantity"}
            or not text(item["kit_code"])
            or not number(item["quantity"])
            or item["quantity"] <= 0
        ):
            return error(400, "invalid kit batch")
    if record["stage"] != "submitted":
        return error(409, "onboarding not submitted")
    batch_id = next_batch
    next_batch += 1
    total = sum(item["quantity"] for item in body["items"])
    batch = {
        "id": batch_id,
        "onboarding_id": record_id,
        "delivery_address": body["delivery_address"],
        "fulfillment_method": body["fulfillment_method"],
        "items": [dict(item) for item in body["items"]],
        "total_quantity": total,
    }
    batches[record_id].append(batch)
    integrations.track(
        "kit_batch_created",
        {"onboarding_id": record_id, "batch_id": batch_id, "total_quantity": total},
    )
    sent_to[record_id].add("analytics")
    log.info("created kit batch %s for onboarding %s", batch_id, record_id)
    return batch


@app.get("/onboardings/{record_id}/your-data")
def your_data(record_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(record_id, x_user_id)
    if record is None:
        return error(404, f"onboarding not found for {x_user_id}")
    return {
        "record": dict(record),
        "kit_batches": [dict(batch) for batch in batches[record_id]],
        "shared_with": sorted(sent_to[record_id]),
    }
