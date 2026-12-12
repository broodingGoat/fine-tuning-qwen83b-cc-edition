import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
kit_batches = {}
sequence = {"subscription": 0, "batch": 0}
FIELDS = ("email", "name", "interests", "signup_source", "sample_credits")
INTERESTS = frozenset(("design", "science", "cooking"))


def err(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def object_from(request):
    try:
        result = await request.json()
        return result if type(result) is dict else None
    except (ValueError, UnicodeError):
        return None


def check_fields(payload, required):
    if payload is None or any(key not in FIELDS for key in payload):
        return "invalid input"
    if required and any(key not in payload for key in ("email", "name", "interests")):
        return "missing field"
    checks = {
        "email": lambda v: type(v) is str,
        "name": lambda v: type(v) is str and bool(v.strip()),
        "interests": lambda v: type(v) is list and bool(v)
        and all(type(x) is str and x in INTERESTS for x in v),
        "signup_source": lambda v: v is None or type(v) is str,
        "sample_credits": lambda v: type(v) is int and v >= 0,
    }
    for key, value in payload.items():
        if not checks[key](value):
            return "invalid " + key
    return None


def find(number, user):
    entry = records.get(number)
    if user is None or entry is None or entry["owner"] != user:
        return None
    return entry


def show(entry):
    return {"id": entry["id"], **{field: entry[field] for field in FIELDS}}


def check_batch(payload):
    if payload is None or set(payload) != {"items"}:
        return False
    lines = payload["items"]
    if type(lines) is not list or not lines:
        return False
    for line in lines:
        if type(line) is not dict or set(line) != {"kit_code", "quantity"}:
            return False
        if type(line["kit_code"]) is not str or not line["kit_code"].strip():
            return False
        if type(line["quantity"]) is not int or line["quantity"] <= 0:
            return False
    return True


@app.post("/subscriptions")
async def signup(request: Request, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return err(422, "missing user")
    payload = await object_from(request)
    issue = check_fields(payload, True)
    if issue:
        return err(422, issue)
    if any(entry["email"] == payload["email"] for entry in records.values()):
        return err(400, "subscription already exists")
    sequence["subscription"] += 1
    number = sequence["subscription"]
    record = {
        "id": number,
        "owner": x_user_id,
        "email": payload["email"],
        "name": payload["name"],
        "interests": list(payload["interests"]),
        "signup_source": payload.get("signup_source"),
        "sample_credits": payload.get("sample_credits", 0),
    }
    records[number] = record
    logger.info("created subscription %s", number)
    return {"id": number}


@app.get("/subscriptions/{subscription_id}")
def read(subscription_id: int, x_user_id: str | None = Header(default=None)):
    entry = find(subscription_id, x_user_id)
    if entry is None:
        return err(404, "subscription not found")
    logger.info("read subscription %s", subscription_id)
    return show(entry)


@app.patch("/subscriptions/{subscription_id}")
async def edit(
    subscription_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    entry = find(subscription_id, x_user_id)
    if entry is None:
        return err(404, "subscription not found")
    changes = await object_from(request)
    issue = check_fields(changes, False)
    if issue:
        return err(422, issue)
    if "email" in changes and any(
        number != subscription_id and value["email"] == changes["email"]
        for number, value in records.items()
    ):
        return err(400, "subscription already exists")
    entry.update(changes)
    logger.info("edited subscription %s", subscription_id)
    return show(entry)


@app.get("/subscriptions/{subscription_id}/summary")
def overview(subscription_id: int, x_user_id: str | None = Header(default=None)):
    entry = find(subscription_id, x_user_id)
    if entry is None:
        return err(404, "subscription not found")
    logger.info("read summary %s", subscription_id)
    return {
        "id": entry["id"],
        "name": entry["name"],
        "interests": entry["interests"],
    }


@app.post("/subscriptions/{subscription_id}/kits")
async def kits(
    subscription_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    entry = find(subscription_id, x_user_id)
    if entry is None:
        return err(404, "subscription not found")
    payload = await object_from(request)
    if not check_batch(payload):
        return err(422, "invalid items")
    total = sum(line["quantity"] for line in payload["items"])
    if total > entry["sample_credits"]:
        return err(400, "insufficient sample credits")
    sequence["batch"] += 1
    number = sequence["batch"]
    kit_batches[number] = {
        "subscription_id": subscription_id,
        "items": [line.copy() for line in payload["items"]],
        "total": total,
    }
    logger.info("created kit batch %s", number)
    return {"batch_id": number, "total": total}
