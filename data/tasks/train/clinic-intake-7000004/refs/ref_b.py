import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
refill_requests = {}
record_ids = count(1)
refill_ids = count(1)
EDITABLE = {"name", "dob", "conditions", "reminder_enabled", "state"}


def fail(status, text):
    return JSONResponse({"detail": text}, status_code=status)


def identity(header):
    if header is None or not header.strip():
        return fail(400, "Missing user header")
    return None


def lookup(number, header):
    item = records.get(number)
    return item if item is not None and item["owner"] == header else None


async def read_object(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def check_intake(data, creating=False):
    if data is None or (creating and not {"name", "dob"} <= data.keys()):
        return fail(400, "Invalid intake")
    for field in ("name", "dob", "state"):
        if field in data and not isinstance(data[field], str):
            return fail(400, "Invalid intake")
    if "conditions" in data:
        conditions = data["conditions"]
        if not isinstance(conditions, list) or any(
            not isinstance(condition, str) for condition in conditions
        ):
            return fail(400, "Invalid intake")
    if "reminder_enabled" in data and type(data["reminder_enabled"]) is not bool:
        return fail(400, "Invalid intake")
    if "state" in data and data["state"] not in ("draft", "submitted"):
        return fail(400, "state must be one of: draft, submitted")
    return None


def check_lines(data):
    if data is None or not isinstance(data.get("medications"), list):
        return fail(400, "Invalid medications")
    for line in data["medications"]:
        if not isinstance(line, dict) or not isinstance(line.get("name"), str):
            return fail(400, "Invalid medications")
        quantity = line.get("quantity")
        if type(quantity) is not int or quantity <= 0:
            return fail(400, "Invalid medications")
    return None


def public(item):
    return {key: value for key, value in item.items() if key != "owner"}


@app.post("/intakes")
async def new_intake(request: Request, x_user_id: str | None = Header(None)):
    if (problem := identity(x_user_id)) is not None:
        return problem
    data = await read_object(request)
    if (problem := check_intake(data, creating=True)) is not None:
        return problem
    number = next(record_ids)
    records[number] = {
        "id": number,
        "owner": x_user_id,
        "name": data["name"],
        "dob": data["dob"],
        "conditions": list(data.get("conditions", [])),
        "reminder_enabled": data.get("reminder_enabled", True),
        "state": "draft",
    }
    log.info("created intake %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/intakes")
def browse(x_user_id: str | None = Header(None)):
    if (problem := identity(x_user_id)) is not None:
        return problem
    log.info("listed intakes")
    return {
        "intakes": [
            {key: item[key] for key in ("id", "name", "state")}
            for item in records.values()
            if item["owner"] == x_user_id
        ]
    }


@app.get("/intakes/{intake_id}")
def show(intake_id: int, x_user_id: str | None = Header(None)):
    if (problem := identity(x_user_id)) is not None:
        return problem
    item = lookup(intake_id, x_user_id)
    if item is None:
        return fail(404, "Intake not found")
    log.info("viewed intake %s", intake_id)
    return public(item)


@app.put("/intakes/{intake_id}")
async def edit(intake_id: int, request: Request, x_user_id: str | None = Header(None)):
    if (problem := identity(x_user_id)) is not None:
        return problem
    item = lookup(intake_id, x_user_id)
    if item is None:
        return fail(404, "Intake not found")
    if item["state"] == "submitted":
        return fail(409, "Intake cannot be changed")
    data = await read_object(request)
    if (problem := check_intake(data)) is not None:
        return problem
    item.update({key: value for key, value in data.items() if key in EDITABLE})
    log.info("updated intake %s", intake_id)
    return public(item)


@app.post("/intakes/{intake_id}/refills")
async def request_refill(
    intake_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if (problem := identity(x_user_id)) is not None:
        return problem
    item = lookup(intake_id, x_user_id)
    if item is None:
        return fail(404, "Intake not found")
    if item["state"] == "submitted":
        return fail(409, "Intake cannot receive refills")
    data = await read_object(request)
    if (problem := check_lines(data)) is not None:
        return problem
    number = next(refill_ids)
    result = {
        "id": number,
        "intake_id": intake_id,
        "total": sum(line["quantity"] for line in data["medications"]),
    }
    refill_requests[number] = {**result, "medications": data["medications"]}
    log.info("created refill %s", number)
    return JSONResponse(result, status_code=201)
