import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
subscriptions = {}
batches = {}
next_subscription = 1
next_batch = 1
FIELDS = {"email", "name", "interests", "weekly_digest", "signup_note"}
INTERESTS = {"general", "events", "paused"}
KIT_SIZE = {"starter": 1, "deluxe": 3}


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def read_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def check_fields(body, creating=False):
    if body is None or set(body) - FIELDS:
        return fail(400, "invalid input")
    if creating and not {"email", "name", "interests"} <= set(body):
        return fail(400, "missing field")
    for field in ("email", "name", "signup_note"):
        if field in body and (
            not isinstance(body[field], str)
            or (field != "signup_note" and not body[field].strip())
        ):
            return fail(400, "invalid input")
    if "weekly_digest" in body and type(body["weekly_digest"]) is not bool:
        return fail(400, "invalid input")
    if "interests" in body:
        if not isinstance(body["interests"], str):
            return fail(400, "invalid input")
        if body["interests"] not in INTERESTS:
            return fail(422, "invalid interests")
    return None


def owned(sid, user):
    record = subscriptions.get(sid)
    return record if record is not None and record["owner"] == user else None


def email_taken(address, except_id=None):
    return any(
        sid != except_id and record["email"] == address
        for sid, record in subscriptions.items()
    )


@app.post("/subscriptions")
async def signup(request: Request, x_user_id: str | None = Header(None)):
    global next_subscription
    if not x_user_id:
        return fail(400, "missing user")
    body = await read_body(request)
    problem = check_fields(body, creating=True)
    if problem is not None:
        return problem
    if email_taken(body["email"]):
        return fail(409, "subscription already exists")
    sid = next_subscription
    next_subscription += 1
    subscriptions[sid] = {
        "id": sid, "owner": x_user_id,
        "email": body["email"], "name": body["name"],
        "interests": body["interests"],
        "weekly_digest": body.get("weekly_digest", False),
        "signup_note": body.get("signup_note", ""),
    }
    log.info("subscription created id=%s", sid)
    return JSONResponse(status_code=201, content={"id": sid})


@app.get("/subscriptions/{subscription_id}")
async def detail(subscription_id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return fail(400, "missing user")
    record = owned(subscription_id, x_user_id)
    if record is None:
        return fail(404, "subscription not found")
    log.info("subscription viewed id=%s", subscription_id)
    return {key: record[key] for key in FIELDS | {"id"}}


@app.patch("/subscriptions/{subscription_id}")
async def update(subscription_id: int, request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return fail(400, "missing user")
    record = owned(subscription_id, x_user_id)
    if record is None:
        return fail(404, "subscription not found")
    body = await read_body(request)
    problem = check_fields(body)
    if problem is not None:
        return problem
    if "email" in body and email_taken(body["email"], subscription_id):
        return fail(409, "subscription already exists")
    record.update(body)
    log.info("subscription updated id=%s", subscription_id)
    return {key: record[key] for key in FIELDS | {"id"}}


@app.post("/subscriptions/{subscription_id}/sample-kits")
async def sample_kits(subscription_id: int, request: Request, x_user_id: str | None = Header(None)):
    global next_batch
    if not x_user_id:
        return fail(400, "missing user")
    record = owned(subscription_id, x_user_id)
    if record is None:
        return fail(404, "subscription not found")
    body = await read_body(request)
    if body is None or set(body) != {"items"} or not isinstance(body["items"], list) or not body["items"]:
        return fail(400, "invalid items")
    items = body["items"]
    for item in items:
        if (
            not isinstance(item, dict) or set(item) != {"code", "quantity"}
            or not isinstance(item["code"], str) or item["code"] not in KIT_SIZE
            or type(item["quantity"]) is not int or item["quantity"] <= 0
        ):
            return fail(400, "invalid items")
    if record["interests"] == "paused":
        return fail(409, "subscription paused")
    bid = next_batch
    next_batch += 1
    total = sum(KIT_SIZE[item["code"]] * item["quantity"] for item in items)
    batches[bid] = {
        "id": bid, "subscription_id": subscription_id,
        "items": [item.copy() for item in items], "total": total,
    }
    log.info("sample batch created id=%s", bid)
    return JSONResponse(
        status_code=201,
        content={"id": bid, "subscription_id": subscription_id, "total": total},
    )


@app.get("/admin/subscriptions/summary")
async def summary():
    log.info("subscription summary viewed")
    return {"subscriptions": [
        {
            "id": record["id"],
            "name": record["name"],
            "interests": record["interests"],
            "email": record["email"],
            "signup_note": record["signup_note"],
        }
        for record in subscriptions.values()
    ]}
