import logging
from itertools import count

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
subscriptions = {}
kit_requests = {}
subscription_ids = count(1)
kit_ids = count(1)
allowed_interests = frozenset(("news", "events", "offers"))
prices = {"sticker": 2, "postcard": 3}


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "invalid input"}, status_code=422)


def reject(code, detail):
    raise HTTPException(status_code=code, detail=detail)


def require_dict(body):
    if type(body) is not dict:
        reject(422, "invalid input")
    return body


def check_subscription(body, creating):
    raw = require_dict(body)
    allowed = {"email", "name", "interests", "active"}
    if raw.keys() - allowed or (creating and not {"email", "name"} <= raw.keys()):
        reject(422, "invalid input")

    checked = dict(raw)
    for key in ("email", "name"):
        if key in checked and type(checked[key]) is not str:
            reject(422, "invalid input")
    if "active" in checked and type(checked["active"]) is not bool:
        reject(422, "invalid input")
    if "interests" in checked:
        options = checked["interests"]
        if type(options) is not list or any(type(x) is not str for x in options):
            reject(422, "invalid input")
        if any(x not in allowed_interests for x in options):
            reject(422, "invalid interests")
        checked["interests"] = options.copy()
    return checked


def caller(header):
    if not header:
        reject(422, "missing user")
    return header


def find(subscription_id, header):
    user = caller(header)
    row = subscriptions.get(subscription_id)
    if row is None or row["user"] != user:
        reject(404, "not found")
    return row


def response_record(row):
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "interests": row["interests"].copy(),
        "active": row["active"],
    }


def checked_items(body):
    raw = require_dict(body)
    if raw.keys() != {"items"} or type(raw["items"]) is not list or not raw["items"]:
        reject(422, "invalid input")

    result = []
    for line in raw["items"]:
        if type(line) is not dict or line.keys() != {"code", "quantity"}:
            reject(422, "invalid input")
        code, quantity = line["code"], line["quantity"]
        if type(code) is not str:
            reject(422, "invalid input")
        if code not in prices:
            reject(422, "invalid code")
        if type(quantity) is not int or quantity < 1:
            reject(422, "invalid input")
        result.append({"code": code, "quantity": quantity})
    return result


@app.post("/subscriptions", status_code=201)
def subscribe(body: object = Body(...), x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    changes = check_subscription(body, creating=True)
    sid = next(subscription_ids)
    subscriptions[sid] = dict(
        id=sid,
        user=user,
        email=changes["email"],
        name=changes["name"],
        interests=changes.get("interests", []),
        active=changes.get("active", True),
    )
    logger.info("created subscription %s", sid)
    return {"id": sid}


@app.get("/subscriptions/{subscription_id}")
def read(subscription_id: int, x_user_id: str | None = Header(None)):
    row = find(subscription_id, x_user_id)
    logger.info("read subscription %s", subscription_id)
    return response_record(row)


@app.put("/subscriptions/{subscription_id}")
def change(
    subscription_id: int,
    body: object = Body(...),
    x_user_id: str | None = Header(None),
):
    row = find(subscription_id, x_user_id)
    changes = check_subscription(body, creating=False)
    row.update(changes)
    logger.info("changed subscription %s", subscription_id)
    return response_record(row)


@app.post("/subscriptions/{subscription_id}/kits", status_code=201)
def request_kit(
    subscription_id: int,
    body: object = Body(...),
    x_user_id: str | None = Header(None),
):
    row = find(subscription_id, x_user_id)
    items = checked_items(body)
    if not row["active"]:
        reject(409, "subscription inactive")

    kid = next(kit_ids)
    result = {
        "id": kid,
        "subscription_id": subscription_id,
        "items": items,
        "total": sum(prices[item["code"]] * item["quantity"] for item in items),
    }
    kit_requests[kid] = result
    logger.info("created kit %s for subscription %s", kid, subscription_id)
    return result
