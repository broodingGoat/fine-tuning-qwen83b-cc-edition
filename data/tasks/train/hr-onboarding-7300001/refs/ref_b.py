import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
batch_ids = count(1)
onboardings = {}
kit_batches = {}
service_history = {}


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def payload(request):
    try:
        data = await request.json()
    except Exception:
        return None
    return data if type(data) is dict else None


def good_string(value):
    return type(value) is str


def check_form(data, creating=False):
    if data is None:
        return False
    permitted = {"legal_name", "ssn", "bank_account", "kit_allowance"}
    if not creating:
        permitted.add("stage")
    if any(key not in permitted for key in data):
        return False
    if creating and not {"legal_name", "ssn"} <= data.keys():
        return False
    for key in ("legal_name", "ssn"):
        if key in data and not good_string(data[key]):
            return False
    if "bank_account" in data and data["bank_account"] is not None:
        if not good_string(data["bank_account"]):
            return False
    if "kit_allowance" in data and type(data["kit_allowance"]) is not int:
        return False
    if "stage" in data and not good_string(data["stage"]):
        return False
    return True


def find(record_id, caller):
    value = onboardings.get(record_id)
    if value is None or not caller or value["owner_user_id"] != caller:
        return None
    return value


@app.post("/onboardings")
async def register(request: Request, x_user_id: str | None = Header(None)):
    data = await payload(request)
    if not x_user_id or not check_form(data, creating=True):
        return fail(400, "invalid onboarding")
    record_id = next(ids)
    record = dict(data)
    record.setdefault("bank_account", None)
    record.setdefault("kit_allowance", 0)
    record.update(id=record_id, owner_user_id=x_user_id, stage="draft")
    onboardings[record_id] = record
    kit_batches[record_id] = []
    integrations.track("onboarding_created", {"onboarding_id": record_id})
    service_history[record_id] = {"analytics"}
    logger.info("onboarding created: %d", record_id)
    return {"id": record_id}


@app.get("/onboardings/{record_id}")
def get_onboarding(record_id: int, x_user_id: str | None = Header(None)):
    record = find(record_id, x_user_id)
    return dict(record) if record is not None else fail(404, "onboarding not found")


@app.patch("/onboardings/{record_id}")
async def change_onboarding(
    record_id: int, request: Request, x_user_id: str | None = Header(None)
):
    record = find(record_id, x_user_id)
    if record is None:
        return fail(404, "onboarding not found")
    changes = await payload(request)
    if not check_form(changes):
        return fail(400, "invalid onboarding update")
    if "stage" in changes and changes["stage"] not in {"draft", "submitted"}:
        return fail(400, "stage must be one of: draft, submitted")
    record.update(changes)
    logger.info("onboarding changed: %d", record_id)
    return dict(record)


def check_batch(data):
    if data is None or set(data) != {
        "delivery_address",
        "fulfillment_method",
        "items",
    }:
        return False
    if not good_string(data["delivery_address"]):
        return False
    if not good_string(data["fulfillment_method"]):
        return False
    items = data["items"]
    if type(items) is not list or not items:
        return False
    return all(
        type(item) is dict
        and set(item) == {"kit_code", "quantity"}
        and good_string(item["kit_code"])
        and type(item["quantity"]) is int
        and item["quantity"] > 0
        for item in items
    )


@app.post("/onboardings/{record_id}/kit-batches")
async def add_batch(
    record_id: int, request: Request, x_user_id: str | None = Header(None)
):
    record = find(record_id, x_user_id)
    if record is None:
        return fail(404, "onboarding not found")
    data = await payload(request)
    if not check_batch(data):
        return fail(400, "invalid kit batch")
    if data["fulfillment_method"] not in {"desk", "courier"}:
        return fail(400, "fulfillment_method must be one of: desk, courier")
    if record["stage"] != "submitted":
        return fail(409, "onboarding not submitted")
    batch_id = next(batch_ids)
    total = sum(line["quantity"] for line in data["items"])
    saved = dict(data)
    saved["items"] = [dict(line) for line in data["items"]]
    saved.update(id=batch_id, onboarding_id=record_id, total_quantity=total)
    kit_batches[record_id].append(saved)
    integrations.track(
        "kit_batch_created",
        {"onboarding_id": record_id, "batch_id": batch_id, "total_quantity": total},
    )
    service_history[record_id].add("analytics")
    logger.info("kit batch created: %d", batch_id)
    return dict(saved)


@app.get("/onboardings/{record_id}/your-data")
def inventory(record_id: int, x_user_id: str | None = Header(None)):
    record = find(record_id, x_user_id)
    if record is None:
        return fail(404, "onboarding not found")
    return {
        "record": dict(record),
        "kit_batches": [
            {**batch, "items": [dict(line) for line in batch["items"]]}
            for batch in kit_batches[record_id]
        ],
        "shared_with": sorted(service_history[record_id]),
    }
