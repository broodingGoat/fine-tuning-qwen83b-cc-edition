import logging

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
parts_requests = {}
next_record_id = 1
next_parts_id = 1

CREATE_REQUIRED = ("legal_name", "taxpayer_id", "mailing_address")
TEXT_FIELDS = set(CREATE_REQUIRED)
EDITABLE = TEXT_FIELDS | {"bank_account", "orientation_days", "onboarding_status"}


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def valid_fields(data, allowed, required=()):
    if not isinstance(data, dict):
        return "invalid JSON object"
    if any(key not in allowed for key in data):
        return "unknown field"
    if any(key not in data for key in required):
        return "missing required field"
    for key, value in data.items():
        if key in TEXT_FIELDS and not isinstance(value, str):
            return "invalid field type"
        if key == "bank_account" and value is not None and not isinstance(value, str):
            return "invalid field type"
        if key == "orientation_days" and (
            type(value) is not int or value < 0
        ):
            return "invalid field type"
        if key == "onboarding_status":
            if not isinstance(value, str):
                return "invalid field type"
            if value not in ("draft", "submitted"):
                return "onboarding_status must be one of: draft, submitted"
    return None


def owned(record_id, user_id):
    record = records.get(record_id)
    if record is None or record["owner"] != user_id:
        return None
    return record


def visible(record):
    return {key: value for key, value in record.items() if key != "owner"}


@app.post("/onboardings")
def create(body: dict, x_user_id: str = Header(...)):
    global next_record_id
    problem = valid_fields(
        body, set(CREATE_REQUIRED) | {"bank_account", "orientation_days"},
        CREATE_REQUIRED,
    )
    if problem:
        return error(400, problem)
    record_id = next_record_id
    next_record_id += 1
    records[record_id] = {
        "id": record_id,
        "owner": x_user_id,
        "legal_name": body["legal_name"],
        "taxpayer_id": body["taxpayer_id"],
        "mailing_address": body["mailing_address"],
        "bank_account": body.get("bank_account"),
        "orientation_days": body.get("orientation_days", 0),
        "onboarding_status": "draft",
    }
    logger.info("onboarding created id=%s", record_id)
    return {"id": record_id}


@app.get("/onboardings/{id}")
def detail(id: int, x_user_id: str = Header(...)):
    record = owned(id, x_user_id)
    if record is None:
        return error(404, "onboarding not found")
    logger.info("onboarding viewed id=%s", id)
    return visible(record)


@app.patch("/onboardings/{id}")
def update(id: int, body: dict, x_user_id: str = Header(...)):
    record = owned(id, x_user_id)
    if record is None:
        return error(404, "onboarding not found")
    problem = valid_fields(body, EDITABLE)
    if problem:
        return error(400, problem)
    record.update(body)
    logger.info("onboarding updated id=%s", id)
    return visible(record)


@app.post("/onboardings/{id}/parts-requests")
def add_parts(id: int, body: dict, x_user_id: str = Header(...)):
    global next_parts_id
    record = owned(id, x_user_id)
    if record is None:
        return error(404, "onboarding not found")
    if record["onboarding_status"] != "draft":
        return error(
            400,
            f"onboarding is submitted for taxpayer {record['taxpayer_id']}",
        )
    if not isinstance(body, dict) or set(body) != {"items"}:
        return error(400, "invalid items")
    items = body["items"]
    if not isinstance(items, list) or not items:
        return error(400, "invalid items")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"part_code", "quantity"}:
            return error(400, "invalid item")
        if not isinstance(item["part_code"], str):
            return error(400, "invalid item")
        if type(item["quantity"]) is not int or item["quantity"] < 1:
            return error(400, "invalid quantity")
    request_id = next_parts_id
    next_parts_id += 1
    result = {
        "id": request_id,
        "onboarding_id": id,
        "total_units": sum(item["quantity"] for item in items),
    }
    parts_requests[request_id] = {"owner": x_user_id, "items": items, **result}
    logger.info("parts request created id=%s", request_id)
    return result
