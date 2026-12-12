import copy
import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
intakes = {}
children = {}
outbound = {}
intake_numbers = itertools.count(1)
request_numbers = itertools.count(1)


def error(status, text):
    return JSONResponse({"detail": text}, status_code=status)


def user_error(user):
    return error(400, "X-User-Id is required") if not user else None


def owned(intake_id, user):
    entry = intakes.get(intake_id)
    return entry if entry is not None and entry["owner"] == user else None


def shown(entry):
    return copy.deepcopy(entry["data"])


async def read_object(request):
    try:
        value = await request.json()
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def check_fields(values, required=()):
    if not isinstance(values, dict):
        return "Invalid intake"
    if any(key not in values for key in required):
        return "Missing required field"
    kinds = {
        "name": lambda v: isinstance(v, str),
        "dob": lambda v: isinstance(v, str),
        "conditions": lambda v: isinstance(v, str),
        "medications": lambda v: v is None or isinstance(v, str),
        "revision_count": lambda v: type(v) is int,
    }
    for key, value in values.items():
        if key not in kinds:
            return "Unknown field"
        if not kinds[key](value):
            return "Invalid field type"
    if "conditions" in values and values["conditions"] not in ("none", "ongoing"):
        return "conditions must be one of: none, ongoing"
    return None


def check_items(body):
    if not isinstance(body, dict) or set(body) != {"items"}:
        return "Invalid parts request"
    items = body["items"]
    if not isinstance(items, list) or not items:
        return "Invalid items"
    for item in items:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            return "Invalid item"
        if not isinstance(item["code"], str):
            return "Invalid item"
        if type(item["quantity"]) is not int or item["quantity"] < 1:
            return "Invalid quantity"
    return None


@app.post("/intakes")
async def register(request: Request, x_user_id: str | None = Header(None)):
    if user_error(x_user_id) is not None:
        return user_error(x_user_id)
    body = await read_object(request)
    problem = check_fields(body, ("name", "dob", "conditions"))
    if problem:
        return error(400, problem)
    number = next(intake_numbers)
    data = {
        "id": number,
        "name": body["name"],
        "dob": body["dob"],
        "conditions": body["conditions"],
        "medications": body.get("medications"),
        "revision_count": body.get("revision_count", 0),
    }
    intakes[number] = {"owner": x_user_id, "data": data}
    children[number] = []
    outbound[number] = []
    log.info("intake registered")
    return {"id": number}


@app.get("/intakes/{intake_id}")
def detail(intake_id: int, x_user_id: str | None = Header(None)):
    if user_error(x_user_id) is not None:
        return user_error(x_user_id)
    entry = owned(intake_id, x_user_id)
    return shown(entry) if entry is not None else error(404, "Intake not found")


@app.put("/intakes/{intake_id}")
async def revise(intake_id: int, request: Request, x_user_id: str | None = Header(None)):
    if user_error(x_user_id) is not None:
        return user_error(x_user_id)
    entry = owned(intake_id, x_user_id)
    if entry is None:
        return error(404, "Intake not found")
    body = await read_object(request)
    problem = check_fields(body)
    if problem:
        return error(400, problem)
    entry["data"].update(body)
    log.info("intake revised")
    return shown(entry)


@app.post("/intakes/{intake_id}/parts-requests")
async def request_parts(
    intake_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if user_error(x_user_id) is not None:
        return user_error(x_user_id)
    entry = owned(intake_id, x_user_id)
    if entry is None:
        return error(404, "Intake not found")
    body = await read_object(request)
    problem = check_items(body)
    if problem:
        return error(400, problem)
    if entry["data"]["conditions"] != "ongoing":
        return error(400, "Parts requests require ongoing conditions")
    items = copy.deepcopy(body["items"])
    total = sum(line["quantity"] for line in items)
    result = {
        "id": next(request_numbers),
        "intake_id": intake_id,
        "items": items,
        "total": total,
    }
    children[intake_id].append(result)
    integrations.track("parts_request_created", {"intake_id": intake_id, "total": total})
    outbound[intake_id].append(
        {"service": "analytics", "fields": ["intake_id", "total"]}
    )
    log.info("parts request created")
    return copy.deepcopy(result)


@app.get("/intakes/{intake_id}/your-data")
def inventory(intake_id: int, x_user_id: str | None = Header(None)):
    if user_error(x_user_id) is not None:
        return user_error(x_user_id)
    entry = owned(intake_id, x_user_id)
    if entry is None:
        return error(404, "Intake not found")
    return {
        "record": shown(entry),
        "parts_requests": copy.deepcopy(children[intake_id]),
        "deliveries": copy.deepcopy(outbound[intake_id]),
    }
