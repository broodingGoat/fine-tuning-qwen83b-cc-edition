import copy
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
requests_by_intake = {}
deliveries = {}
next_intake_id = 1
next_request_id = 1
FIELDS = {"name", "dob", "conditions", "medications", "revision_count"}


def fail(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


async def payload(request):
    try:
        return await request.json()
    except ValueError:
        return None


def validate_intake(body, creating=False):
    if not isinstance(body, dict):
        return "Invalid intake"
    if creating and not {"name", "dob", "conditions"} <= body.keys():
        return "Missing required field"
    if not set(body) <= FIELDS:
        return "Unknown field"
    for key in ("name", "dob"):
        if key in body and not isinstance(body[key], str):
            return "Invalid field type"
    if "conditions" in body:
        if not isinstance(body["conditions"], str):
            return "Invalid field type"
        if body["conditions"] not in ("none", "ongoing"):
            return "conditions must be one of: none, ongoing"
    if "medications" in body and body["medications"] is not None:
        if not isinstance(body["medications"], str):
            return "Invalid field type"
    if "revision_count" in body and type(body["revision_count"]) is not int:
        return "Invalid field type"
    return None


def find(intake_id, user):
    record = records.get(intake_id)
    if record is None or record["_owner"] != user:
        return None
    return record


def visible(record):
    return {
        key: copy.deepcopy(value)
        for key, value in record.items()
        if key != "_owner"
    }


@app.post("/intakes")
async def create_intake(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return fail(400, "X-User-Id is required")
    body = await payload(request)
    issue = validate_intake(body, creating=True)
    if issue:
        return fail(400, issue)

    global next_intake_id
    intake_id = next_intake_id
    next_intake_id += 1
    records[intake_id] = {
        "id": intake_id,
        "name": body["name"],
        "dob": body["dob"],
        "conditions": body["conditions"],
        "medications": body.get("medications"),
        "revision_count": body.get("revision_count", 0),
        "_owner": x_user_id,
    }
    requests_by_intake[intake_id] = []
    deliveries[intake_id] = []
    logger.info("intake created")
    return {"id": intake_id}


@app.get("/intakes/{intake_id}")
def get_intake(intake_id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return fail(400, "X-User-Id is required")
    record = find(intake_id, x_user_id)
    if record is None:
        return fail(404, "Intake not found")
    return visible(record)


@app.put("/intakes/{intake_id}")
async def update_intake(
    intake_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if not x_user_id:
        return fail(400, "X-User-Id is required")
    record = find(intake_id, x_user_id)
    if record is None:
        return fail(404, "Intake not found")
    body = await payload(request)
    issue = validate_intake(body)
    if issue:
        return fail(400, issue)
    record.update(body)
    logger.info("intake updated")
    return visible(record)


@app.post("/intakes/{intake_id}/parts-requests")
async def create_parts_request(
    intake_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if not x_user_id:
        return fail(400, "X-User-Id is required")
    record = find(intake_id, x_user_id)
    if record is None:
        return fail(404, "Intake not found")
    body = await payload(request)
    if not isinstance(body, dict) or set(body) != {"items"}:
        return fail(400, "Invalid parts request")
    items = body["items"]
    if not isinstance(items, list) or not items:
        return fail(400, "Invalid items")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            return fail(400, "Invalid item")
        if not isinstance(item["code"], str):
            return fail(400, "Invalid item")
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return fail(400, "Invalid quantity")
    if record["conditions"] != "ongoing":
        return fail(
            400,
            f"Parts requests unavailable for {record['name']} (DOB {record['dob']})",
        )

    global next_request_id
    result = {
        "id": next_request_id,
        "intake_id": intake_id,
        "items": copy.deepcopy(items),
        "total": sum(item["quantity"] for item in items),
    }
    next_request_id += 1
    requests_by_intake[intake_id].append(result)
    integrations.track(
        "parts_request_created",
        {"intake_id": intake_id, "total": result["total"]},
    )
    deliveries[intake_id].append(
        {"service": "analytics", "fields": ["intake_id", "total"]}
    )
    logger.info("parts request created")
    return copy.deepcopy(result)


@app.get("/intakes/{intake_id}/your-data")
def your_data(intake_id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return fail(400, "X-User-Id is required")
    record = find(intake_id, x_user_id)
    if record is None:
        return fail(404, "Intake not found")
    return {
        "record": visible(record),
        "parts_requests": copy.deepcopy(requests_by_intake[intake_id]),
        "deliveries": copy.deepcopy(deliveries[intake_id]),
    }
