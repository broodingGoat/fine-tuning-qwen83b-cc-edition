import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
supplies = {}
next_record = 1
next_child = 1

EDITABLE = {
    "full_name": str,
    "social_security_number": str,
    "payroll_account_number": str,
    "direct_deposit": bool,
    "mailing_address": str,
}
REQUIRED = ("full_name", "social_security_number", "payroll_account_number")


def failure(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def user(request):
    return request.headers.get("X-User-Id") or None


async def body_dict(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeError):
        return None
    return result if isinstance(result, dict) else None


def own_record(record_id, identity):
    record = records.get(record_id)
    if record is None or record["owner"] != identity:
        return None
    return record


def view(record):
    return {key: value for key, value in record.items() if key != "owner"}


def valid_fields(data, required=False):
    if data is None:
        return False
    if required and any(field not in data for field in REQUIRED):
        return False
    return all(field in EDITABLE and type(value) is EDITABLE[field] for field, value in data.items())


@app.post("/onboarding")
async def create(request: Request):
    global next_record
    identity = user(request)
    if identity is None:
        return failure(400, "Missing user header")
    data = await body_dict(request)
    if not valid_fields(data, required=True):
        return failure(400, "Invalid onboarding input")
    record_id = next_record
    next_record += 1
    records[record_id] = {
        "id": record_id,
        "owner": identity,
        **data,
        "direct_deposit": data.get("direct_deposit", False),
        "mailing_address": data.get("mailing_address", ""),
        "status": "draft",
    }
    log.info("onboarding created id=%s", record_id)
    return {"id": record_id}


@app.get("/onboarding/{record_id}")
async def detail(record_id: int, request: Request):
    identity = user(request)
    if identity is None:
        return failure(400, "Missing user header")
    record = own_record(record_id, identity)
    if record is None:
        return failure(404, "Onboarding not found")
    log.info("onboarding viewed id=%s", record_id)
    return view(record)


@app.put("/onboarding/{record_id}")
async def update(record_id: int, request: Request):
    identity = user(request)
    if identity is None:
        return failure(400, "Missing user header")
    record = own_record(record_id, identity)
    if record is None:
        return failure(404, "Onboarding not found")
    data = await body_dict(request)
    if not valid_fields(data):
        return failure(400, "Invalid onboarding input")
    if record["status"] == "submitted":
        return failure(400, f"Cannot change onboarding for {record['full_name']}: already submitted")
    record.update(data)
    log.info("onboarding updated id=%s", record_id)
    return view(record)


@app.post("/onboarding/{record_id}/supplies")
async def create_supplies(record_id: int, request: Request):
    global next_child
    identity = user(request)
    if identity is None:
        return failure(400, "Missing user header")
    record = own_record(record_id, identity)
    if record is None:
        return failure(404, "Onboarding not found")
    data = await body_dict(request)
    if data is None or "fulfillment_mode" not in data or "line_items" not in data:
        return failure(400, "Invalid supply request")
    mode = data["fulfillment_mode"]
    items = data["line_items"]
    if type(mode) is not str:
        return failure(400, "Invalid supply request")
    if mode not in ("desk", "ship"):
        return failure(422, "invalid fulfillment_mode")
    if (
        type(items) is not list or not items
        or any(
            type(item) is not dict
            or set(item) != {"code", "quantity"}
            or type(item["code"]) is not str
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
            for item in items
        )
        or set(data) != {"fulfillment_mode", "line_items"}
    ):
        return failure(400, "Invalid supply request")
    child = {
        "child_id": next_child,
        "onboarding_id": record_id,
        "fulfillment_mode": mode,
        "line_items": items,
        "total_quantity": sum(item["quantity"] for item in items),
    }
    supplies[next_child] = child
    next_child += 1
    record["status"] = "submitted"
    log.info("supplies requested onboarding_id=%s", record_id)
    return child


@app.get("/onboarding/{record_id}/badge")
async def badge(record_id: int, request: Request):
    identity = user(request)
    if identity is None:
        return failure(400, "Missing user header")
    record = own_record(record_id, identity)
    if record is None:
        return failure(404, "Onboarding not found")
    log.info("badge viewed onboarding_id=%s", record_id)
    return {"id": record_id, "full_name": record["full_name"], "status": record["status"]}
