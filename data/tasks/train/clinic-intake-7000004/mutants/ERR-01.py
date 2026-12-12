import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
intakes = {}
owners = {}
refills = {}
next_intake = 1
next_refill = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"detail": message})


def owner(x_user_id):
    return isinstance(x_user_id, str) and bool(x_user_id.strip())


def find(intake_id, x_user_id):
    if intake_id not in intakes or owners.get(intake_id) != x_user_id:
        return None
    return intakes[intake_id]


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_fields(body, required=()):
    if body is None or any(key not in body for key in required):
        return False
    for key, value in body.items():
        if key in ("name", "dob") and not isinstance(value, str):
            return False
        if key == "conditions" and (
            not isinstance(value, list)
            or not all(isinstance(item, str) for item in value)
        ):
            return False
        if key == "reminder_enabled" and not isinstance(value, bool):
            return False
        if key == "state" and not isinstance(value, str):
            return False
    return True


def valid_medications(body):
    if body is None or "medications" not in body:
        return False
    items = body["medications"]
    return isinstance(items, list) and all(
        isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and type(item.get("quantity")) is int
        and item["quantity"] > 0
        for item in items
    )


@app.post("/intakes")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_intake
    if not owner(x_user_id):
        return error(400, "Missing user header")
    body = await payload(request)
    if not valid_fields(body, ("name", "dob")):
        return error(400, "Invalid intake")
    intake_id = next_intake
    next_intake += 1
    intakes[intake_id] = {
        "id": intake_id,
        "name": body["name"],
        "dob": body["dob"],
        "conditions": list(body.get("conditions", [])),
        "reminder_enabled": body.get("reminder_enabled", True),
        "state": "draft",
    }
    owners[intake_id] = x_user_id
    logger.info("intake created id=%s", intake_id)
    return JSONResponse(status_code=201, content={"id": intake_id})


@app.get("/intakes")
def list_intakes(x_user_id: str | None = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "Missing user header")
    rows = [
        {"id": record["id"], "name": record["name"], "state": record["state"]}
        for intake_id, record in intakes.items()
        if owners[intake_id] == x_user_id
    ]
    logger.info("intake list requested")
    return {"intakes": rows}


@app.get("/intakes/{intake_id}")
def detail(intake_id: int, x_user_id: str | None = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "Missing user header")
    record = find(intake_id, x_user_id)
    if record is None:
        return error(404, "Intake not found")
    logger.info("intake viewed id=%s", intake_id)
    return record.copy()


@app.put("/intakes/{intake_id}")
async def update(
    intake_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if not owner(x_user_id):
        return error(400, "Missing user header")
    record = find(intake_id, x_user_id)
    if record is None:
        return error(404, "Intake not found")
    if record["state"] == "submitted":
        return error(409, f"Cannot change intake for {record['name']} ({record['dob']})")
    body = await payload(request)
    if not valid_fields(body):
        return error(400, "Invalid intake")
    if "state" in body and body["state"] not in ("draft", "submitted"):
        return error(400, "state must be one of: draft, submitted")
    record.update({
        key: value for key, value in body.items()
        if key in ("name", "dob", "conditions", "reminder_enabled", "state")
    })
    logger.info("intake updated id=%s", intake_id)
    return record.copy()


@app.post("/intakes/{intake_id}/refills")
async def add_refill(
    intake_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    global next_refill
    if not owner(x_user_id):
        return error(400, "Missing user header")
    record = find(intake_id, x_user_id)
    if record is None:
        return error(404, "Intake not found")
    if record["state"] == "submitted":
        return error(409, "Intake cannot receive refills")
    body = await payload(request)
    if not valid_medications(body):
        return error(400, "Invalid medications")
    refill_id = next_refill
    next_refill += 1
    result = {
        "id": refill_id,
        "intake_id": intake_id,
        "total": sum(item["quantity"] for item in body["medications"]),
    }
    refills[refill_id] = {"medications": body["medications"], **result}
    logger.info("refill created id=%s", refill_id)
    return JSONResponse(status_code=201, content=result)
