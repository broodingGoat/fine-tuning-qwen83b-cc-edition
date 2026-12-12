import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
batches = {}
next_record_id = 1
next_batch_id = 1

FIELDS = ("full_name", "social_security_number", "payroll_account",
          "mailing_city", "kit_allowance", "onboarding_status")
REQUIRED = FIELDS[:3]


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(422, "invalid input")
    if not isinstance(value, dict):
        fail(422, "invalid input")
    return value


def validate_fields(data, creating=False):
    if creating and any(field not in data for field in REQUIRED):
        fail(422, "invalid input")
    if any(field not in FIELDS or (creating and field == "onboarding_status")
           for field in data):
        fail(422, "invalid input")
    for key, value in data.items():
        if key in REQUIRED:
            if not isinstance(value, str) or not value.strip():
                fail(422, "invalid input")
        elif key == "mailing_city":
            if value is not None and not isinstance(value, str):
                fail(422, "invalid input")
        elif key == "kit_allowance":
            if type(value) is not int or value < 0:
                fail(422, "invalid input")
        elif key == "onboarding_status":
            if value not in ("draft", "submitted") or not isinstance(value, str):
                fail(422, "invalid onboarding_status")


def owner(request):
    user = request.headers.get("X-User-Id")
    if not user:
        fail(422, "invalid input")
    return user


def find(record_id, user):
    record = records.get(record_id)
    if record is None or record["_owner"] != user:
        fail(404, "not found")
    return record


def public(record):
    return {field: record[field] for field in ("id", *FIELDS)}


@app.post("/onboarding")
async def create(request: Request):
    global next_record_id
    user = owner(request)
    data = await object_body(request)
    validate_fields(data, creating=True)
    record_id = next_record_id
    next_record_id += 1
    records[record_id] = {
        "id": record_id,
        "full_name": data["full_name"],
        "social_security_number": data["social_security_number"],
        "payroll_account": data["payroll_account"],
        "mailing_city": data.get("mailing_city"),
        "kit_allowance": data.get("kit_allowance", 0),
        "onboarding_status": "draft",
        "_owner": user,
    }
    logger.info("onboarding_created id=%s", record_id)
    return {"id": record_id}


@app.get("/onboarding/{record_id}")
async def detail(record_id: int, request: Request):
    record = find(record_id, owner(request))
    logger.info("onboarding_viewed id=%s", record_id)
    return public(record)


@app.put("/onboarding/{record_id}")
async def update(record_id: int, request: Request):
    record = find(record_id, owner(request))
    if record["onboarding_status"] == "submitted":
        fail(
            400,
            "form already submitted for "
            + record["full_name"]
            + " ("
            + record["social_security_number"]
            + ")",
        )
    data = await object_body(request)
    validate_fields(data)
    record.update(data)
    logger.info("onboarding_updated id=%s", record_id)
    return public(record)


@app.post("/onboarding/{record_id}/kit-batches")
async def add_batch(record_id: int, request: Request):
    global next_batch_id
    record = find(record_id, owner(request))
    if record["onboarding_status"] == "submitted":
        fail(400, "form already submitted")
    data = await object_body(request)
    items = data.get("items")
    if set(data) != {"items"} or not isinstance(items, list) or not items:
        fail(422, "invalid input")
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"kit_code", "quantity"}
                or not isinstance(item["kit_code"], str)
                or not item["kit_code"].strip()
                or type(item["quantity"]) is not int
                or item["quantity"] <= 0):
            fail(422, "invalid input")
    batch_id = next_batch_id
    next_batch_id += 1
    total = sum(item["quantity"] for item in items)
    batches[batch_id] = {"form_id": record_id, "items": items, "total_units": total}
    logger.info("kit_batch_created id=%s", batch_id)
    return {"batch_id": batch_id, "total_units": total}


@app.get("/admin/onboarding-overview")
async def overview():
    logger.info("onboarding_overview_viewed")
    return {"records": [
        {"id": record["id"], "full_name": record["full_name"],
         "mailing_city": record["mailing_city"],
         "onboarding_status": record["onboarding_status"]}
        for record in records.values()
    ]}
