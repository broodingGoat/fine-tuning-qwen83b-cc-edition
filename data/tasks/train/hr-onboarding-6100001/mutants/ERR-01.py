import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
owners = {}
batches = {}
next_record_id = 1
next_batch_id = 1

FIELDS = (
    "full_name",
    "social_security_number",
    "direct_deposit_account",
    "mailing_address",
    "orientation_sessions",
)
REQUIRED = FIELDS[:3]


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def form_error(body, partial=False):
    if body is None or any(key not in FIELDS for key in body):
        return "invalid form"
    if not partial and any(key not in body for key in REQUIRED):
        return "missing form field"
    for key in REQUIRED:
        if key in body and (not isinstance(body[key], str) or not body[key].strip()):
            return "invalid form field"
    if "mailing_address" in body and body["mailing_address"] is not None:
        if not isinstance(body["mailing_address"], str):
            return "invalid form field"
    if "orientation_sessions" in body:
        count = body["orientation_sessions"]
        if type(count) is not int or count < 0:
            return "invalid form field"
    return None


def kit_error(body):
    if body is None:
        return "invalid batch"
    if "kit_type" not in body or not isinstance(body["kit_type"], str):
        return "invalid batch"
    if body["kit_type"] not in ("desk", "field"):
        return "kit_type must be one of: desk, field"
    if set(body) != {"kit_type", "items"}:
        return "invalid batch"
    items = body["items"]
    if not isinstance(items, list) or not items:
        return "invalid batch"
    for item in items:
        if not isinstance(item, dict) or set(item) != {"kit_code", "quantity"}:
            return "invalid batch item"
        if not isinstance(item["kit_code"], str) or not item["kit_code"].strip():
            return "invalid batch item"
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return "invalid batch item"
    return None


def owned(record_id, user_id):
    if owners.get(record_id) != user_id:
        return None
    return records.get(record_id)


@app.post("/onboarding", status_code=201)
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_record_id
    if not x_user_id:
        return error(400, "missing user")
    data = await body_object(request)
    problem = form_error(data)
    if problem:
        if data is not None and "orientation_sessions" in data and (
            type(data["orientation_sessions"]) is not int
            or data["orientation_sessions"] < 0
        ):
            return error(400, f"invalid orientation_sessions: {data['orientation_sessions']}")
        return error(400, problem)
    record_id = next_record_id
    next_record_id += 1
    records[record_id] = {
        "id": record_id,
        "full_name": data["full_name"],
        "social_security_number": data["social_security_number"],
        "direct_deposit_account": data["direct_deposit_account"],
        "mailing_address": data.get("mailing_address"),
        "orientation_sessions": data.get("orientation_sessions", 0),
    }
    owners[record_id] = x_user_id
    log.info("onboarding_created id=%s", record_id)
    return {"id": record_id}


@app.get("/onboarding/{record_id}")
async def detail(record_id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(400, "missing user")
    record = owned(record_id, x_user_id)
    if record is None:
        return error(404, "form not found")
    log.info("onboarding_viewed id=%s", record_id)
    return dict(record)


@app.put("/onboarding/{record_id}")
async def update(
    record_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if not x_user_id:
        return error(400, "missing user")
    record = owned(record_id, x_user_id)
    if record is None:
        return error(404, "form not found")
    data = await body_object(request)
    problem = form_error(data, partial=True)
    if problem:
        return error(400, problem)
    record.update(data)
    log.info("onboarding_updated id=%s", record_id)
    return dict(record)


@app.post("/onboarding/{record_id}/sample-kits", status_code=201)
async def add_batch(
    record_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    global next_batch_id
    if not x_user_id:
        return error(400, "missing user")
    record = owned(record_id, x_user_id)
    if record is None:
        return error(404, "form not found")
    data = await body_object(request)
    problem = kit_error(data)
    if problem:
        if data is not None and isinstance(data.get("items"), list):
            for item in data["items"]:
                if isinstance(item, dict) and "quantity" in item:
                    quantity = item["quantity"]
                    if type(quantity) is not int or quantity <= 0:
                        return error(400, f"invalid quantity: {quantity}")
        return error(400, problem)
    if record["orientation_sessions"] > 0:
        return error(409, "orientation already started")
    batch_id = next_batch_id
    next_batch_id += 1
    batch = {
        "batch_id": batch_id,
        "record_id": record_id,
        "kit_type": data["kit_type"],
        "items": [dict(item) for item in data["items"]],
        "total": sum(item["quantity"] for item in data["items"]),
    }
    batches[batch_id] = batch
    log.info("sample_kits_created id=%s batch_id=%s", record_id, batch_id)
    return {
        "batch_id": batch_id,
        "kit_type": batch["kit_type"],
        "total": batch["total"],
    }


@app.delete("/onboarding/{record_id}")
async def delete(record_id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(400, "missing user")
    if owned(record_id, x_user_id) is None:
        return error(404, "form not found")
    del records[record_id]
    del owners[record_id]
    for batch_id in [key for key, batch in batches.items() if batch["record_id"] == record_id]:
        del batches[batch_id]
    log.info("onboarding_deleted id=%s", record_id)
    return {"deleted": True}
