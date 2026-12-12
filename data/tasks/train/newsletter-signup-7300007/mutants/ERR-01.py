import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
subscriptions = {}
batches = {}
next_subscription_id = 1
next_batch_id = 1
CHOICES = {"design", "science", "cooking"}


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_subscription(data, creating):
    if not isinstance(data, dict):
        return "invalid input"
    allowed = {"email", "name", "interests", "signup_source", "sample_credits"}
    if set(data) - allowed:
        return "invalid input"
    if creating and not {"email", "name", "interests"} <= set(data):
        return "missing field"
    if "email" in data and not isinstance(data["email"], str):
        return "invalid email"
    if "name" in data and (
        not isinstance(data["name"], str) or not data["name"].strip()
    ):
        return "invalid name"
    if "interests" in data and (
        not isinstance(data["interests"], list)
        or not data["interests"]
        or any(type(item) is not str or item not in CHOICES for item in data["interests"])
    ):
        return "invalid interests"
    if "signup_source" in data and data["signup_source"] is not None and not isinstance(
        data["signup_source"], str
    ):
        return "invalid signup_source"
    if "sample_credits" in data and (
        type(data["sample_credits"]) is not int or data["sample_credits"] < 0
    ):
        return "invalid sample_credits"
    return None


def owned(sid, uid):
    record = subscriptions.get(sid)
    return record if record is not None and uid is not None and record["_owner"] == uid else None


def public(record):
    return {key: record[key] for key in (
        "id", "email", "name", "interests", "signup_source", "sample_credits"
    )}


def valid_items(data):
    if not isinstance(data, dict) or set(data) != {"items"}:
        return False
    items = data["items"]
    return (
        isinstance(items, list)
        and bool(items)
        and all(
            isinstance(item, dict)
            and set(item) == {"kit_code", "quantity"}
            and isinstance(item["kit_code"], str)
            and bool(item["kit_code"].strip())
            and type(item["quantity"]) is int
            and item["quantity"] > 0
            for item in items
        )
    )


@app.post("/subscriptions")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_subscription_id
    if x_user_id is None:
        return failure(422, "missing user")
    data = await body_object(request)
    problem = valid_subscription(data, True)
    if problem:
        return failure(422, problem)
    if any(record["email"] == data["email"] for record in subscriptions.values()):
        return failure(400, f"subscription already exists: {data['email']}")
    sid = next_subscription_id
    next_subscription_id += 1
    subscriptions[sid] = {
        "id": sid,
        "email": data["email"],
        "name": data["name"],
        "interests": list(data["interests"]),
        "signup_source": data.get("signup_source"),
        "sample_credits": data.get("sample_credits", 0),
        "_owner": x_user_id,
    }
    log.info("subscription created id=%s", sid)
    return {"id": sid}


@app.get("/subscriptions/{subscription_id}")
def detail(subscription_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(subscription_id, x_user_id)
    if record is None:
        return failure(404, "subscription not found")
    log.info("subscription viewed id=%s", subscription_id)
    return public(record)


@app.patch("/subscriptions/{subscription_id}")
async def update(
    subscription_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    record = owned(subscription_id, x_user_id)
    if record is None:
        return failure(404, "subscription not found")
    data = await body_object(request)
    problem = valid_subscription(data, False)
    if problem:
        return failure(422, problem)
    if "email" in data and any(
        other["email"] == data["email"] and sid != subscription_id
        for sid, other in subscriptions.items()
    ):
        return failure(400, f"subscription already exists: {data['email']}")
    record.update(data)
    log.info("subscription updated id=%s", subscription_id)
    return public(record)


@app.get("/subscriptions/{subscription_id}/summary")
def summary(subscription_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(subscription_id, x_user_id)
    if record is None:
        return failure(404, "subscription not found")
    log.info("subscription summary viewed id=%s", subscription_id)
    return {key: record[key] for key in ("id", "name", "interests")}


@app.post("/subscriptions/{subscription_id}/kits")
async def create_batch(
    subscription_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    global next_batch_id
    record = owned(subscription_id, x_user_id)
    if record is None:
        return failure(404, "subscription not found")
    data = await body_object(request)
    if not valid_items(data):
        return failure(422, "invalid items")
    total = sum(item["quantity"] for item in data["items"])
    if total > record["sample_credits"]:
        return failure(400, "insufficient sample credits")
    bid = next_batch_id
    next_batch_id += 1
    batches[bid] = {
        "batch_id": bid,
        "subscription_id": subscription_id,
        "items": [dict(item) for item in data["items"]],
        "total": total,
    }
    log.info("sample kit batch created id=%s", bid)
    return {"batch_id": bid, "total": total}
