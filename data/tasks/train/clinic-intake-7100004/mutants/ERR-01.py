import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
intakes = {}
services = {}
next_intake_id = 1
next_service_id = 1
FIELDS = {"name", "dob", "intake_stage", "medications", "symptom_days"}
PRICES = {"condition_review": 30, "medication_review": 50}


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def read_json(request):
    try:
        return await request.json()
    except (ValueError, UnicodeError):
        return None


def payload_error(body, creating=False):
    if not isinstance(body, dict) or any(key not in FIELDS for key in body):
        return "Invalid input"
    if creating and not {"name", "dob", "intake_stage"}.issubset(body):
        return "Missing required fields"
    for key in ("name", "dob"):
        if key in body and (type(body[key]) is not str or not body[key].strip()):
            # Bug: rejected values are interpolated into the HTTP error.
            return f"Invalid {key}: {body[key]}"
    if "intake_stage" in body and (
        type(body["intake_stage"]) is not str
        or body["intake_stage"] not in ("draft", "submitted")
    ):
        return "intake_stage must be one of: draft, submitted"
    if "medications" in body and (
        body["medications"] is not None and type(body["medications"]) is not str
    ):
        return "Invalid input"
    if "symptom_days" in body and (
        type(body["symptom_days"]) is not int or body["symptom_days"] < 0
    ):
        return "Invalid input"
    return None


def owned(number, user):
    record = intakes.get(number)
    if record is None or not user or record["owner_id"] != user:
        return None
    return record


def items_valid(body):
    if type(body) is not dict or set(body) != {"items"}:
        return False
    items = body["items"]
    if type(items) is not list or not items:
        return False
    for item in items:
        if type(item) is not dict or set(item) != {"code", "quantity"}:
            return False
        if type(item["code"]) is not str or item["code"] not in PRICES:
            return False
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return False
    return True


@app.post("/intakes")
async def create_intake(request: Request, x_user_id: str | None = Header(default=None)):
    global next_intake_id
    body = await read_json(request)
    if not x_user_id:
        return failure(400, "Invalid input")
    issue = payload_error(body, creating=True)
    if issue:
        return failure(400, issue)
    number = next_intake_id
    next_intake_id += 1
    record = {
        "id": number, "owner_id": x_user_id,
        "name": body["name"], "dob": body["dob"],
        "intake_stage": body["intake_stage"],
        "medications": None, "symptom_days": 0,
    }
    record.update(body)
    intakes[number] = record
    logger.info("intake created")
    return {"id": number}


@app.get("/intakes/{id}")
def get_intake(id: int, x_user_id: str | None = Header(default=None)):
    record = owned(id, x_user_id)
    if record is None:
        return failure(404, "Intake not found")
    logger.info("intake viewed")
    return record.copy()


@app.patch("/intakes/{id}")
async def update_intake(
    id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    record = owned(id, x_user_id)
    if record is None:
        return failure(404, "Intake not found")
    if record["intake_stage"] == "submitted":
        return failure(400, "Intake already submitted")
    body = await read_json(request)
    issue = payload_error(body)
    if issue:
        return failure(400, issue)
    record.update(body)
    logger.info("intake updated")
    return record.copy()


@app.post("/intakes/{id}/services")
async def add_services(
    id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    global next_service_id
    record = owned(id, x_user_id)
    if record is None:
        return failure(404, "Intake not found")
    if record["intake_stage"] == "submitted":
        return failure(400, "Intake already submitted")
    body = await read_json(request)
    if not items_valid(body):
        return failure(400, "Invalid items")
    number = next_service_id
    next_service_id += 1
    entry = {
        "id": number,
        "intake_id": id,
        "items": [item.copy() for item in body["items"]],
        "total": sum(PRICES[item["code"]] * item["quantity"] for item in body["items"]),
    }
    services[number] = entry
    logger.info("services added")
    return entry.copy()
