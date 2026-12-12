import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
sample_batches = {}
record_ids = count(1)
batch_ids = count(1)
public_fields = ("id", "email", "name", "interests", "weekly_digest", "signup_note")
editable = set(public_fields) - {"id"}


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def input_problem_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


async def payload(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        raise InputProblem(400, "invalid input")
    if type(data) is not dict:
        raise InputProblem(400, "invalid input")
    return data


def validate(data, required=()):
    if not set(required).issubset(data):
        raise InputProblem(400, "missing field")
    if data.keys() - editable:
        raise InputProblem(400, "invalid input")
    for key in ("email", "name"):
        if key in data and (type(data[key]) is not str or not data[key].strip()):
            raise InputProblem(400, "invalid input")
    if "signup_note" in data and type(data["signup_note"]) is not str:
        raise InputProblem(400, "invalid input")
    if "weekly_digest" in data and type(data["weekly_digest"]) is not bool:
        raise InputProblem(400, "invalid input")
    if "interests" in data:
        if type(data["interests"]) is not str:
            raise InputProblem(400, "invalid input")
        if data["interests"] not in ("general", "events", "paused"):
            raise InputProblem(422, "invalid interests")


def require_user(user):
    if not user:
        raise InputProblem(400, "missing user")


def find(record_id, user):
    found = records.get(record_id)
    if found is None or found["owner"] != user:
        raise InputProblem(404, "subscription not found")
    return found


def unique_email(address, except_id=None):
    if any(row["email"] == address and row["id"] != except_id for row in records.values()):
        raise InputProblem(409, "subscription already exists")


def display(row):
    return {field: row[field] for field in public_fields}


@app.post("/subscriptions", status_code=201)
async def create(request: Request, x_user_id: str | None = Header(None)):
    require_user(x_user_id)
    data = await payload(request)
    validate(data, required=("email", "name", "interests"))
    unique_email(data["email"])
    identifier = next(record_ids)
    row = dict(data)
    row.setdefault("weekly_digest", False)
    row.setdefault("signup_note", "")
    row.update(id=identifier, owner=x_user_id)
    records[identifier] = row
    logger.info("created subscription %s", identifier)
    return {"id": identifier}


@app.get("/subscriptions/{subscription_id}")
async def get_subscription(subscription_id: int, x_user_id: str | None = Header(None)):
    require_user(x_user_id)
    row = find(subscription_id, x_user_id)
    logger.info("read subscription %s", subscription_id)
    return display(row)


@app.patch("/subscriptions/{subscription_id}")
async def patch_subscription(subscription_id: int, request: Request, x_user_id: str | None = Header(None)):
    require_user(x_user_id)
    row = find(subscription_id, x_user_id)
    changes = await payload(request)
    validate(changes)
    if "email" in changes:
        unique_email(changes["email"], subscription_id)
    row.update(changes)
    logger.info("changed subscription %s", subscription_id)
    return display(row)


@app.post("/subscriptions/{subscription_id}/sample-kits", status_code=201)
async def create_batch(subscription_id: int, request: Request, x_user_id: str | None = Header(None)):
    require_user(x_user_id)
    row = find(subscription_id, x_user_id)
    data = await payload(request)
    items = data.get("items")
    if set(data) != {"items"} or type(items) is not list or not items:
        raise InputProblem(400, "invalid items")
    sizes = {"starter": 1, "deluxe": 3}
    total = 0
    for item in items:
        if type(item) is not dict or set(item) != {"code", "quantity"}:
            raise InputProblem(400, "invalid items")
        code, quantity = item["code"], item["quantity"]
        if type(code) is not str or code not in sizes or type(quantity) is not int or quantity < 1:
            raise InputProblem(400, "invalid items")
        total += sizes[code] * quantity
    if row["interests"] == "paused":
        raise InputProblem(409, "subscription paused")
    identifier = next(batch_ids)
    sample_batches[identifier] = {
        "id": identifier, "subscription_id": subscription_id,
        "items": [dict(item) for item in items], "total": total,
    }
    logger.info("created sample batch %s", identifier)
    return {"id": identifier, "subscription_id": subscription_id, "total": total}


@app.get("/admin/subscriptions/summary")
async def admin_summary():
    logger.info("read subscription summary")
    return {"subscriptions": [
        {"id": row["id"], "name": row["name"], "interests": row["interests"]}
        for row in records.values()
    ]}
