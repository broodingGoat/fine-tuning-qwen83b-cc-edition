import logging

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
kits = {}
next_record = 1
next_kit = 1
INTERESTS = {"news", "events", "offers"}
PRICES = {"sticker": 2, "postcard": 3}


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "invalid input"})


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


def identity(user):
    if not user:
        fail(422, "missing user")
    return user


def object_body(value):
    if not isinstance(value, dict):
        fail(422, "invalid input")
    return value


def fields(value, partial=False):
    value = object_body(value)
    if set(value) - {"email", "name", "interests", "active"}:
        fail(422, "invalid input")
    if not partial and not {"email", "name"} <= set(value):
        fail(422, "invalid input")

    result = {}
    for field in ("email", "name"):
        if field in value:
            if not isinstance(value[field], str):
                fail(422, "invalid input")
            result[field] = value[field]

    if "interests" in value:
        interests = value["interests"]
        if not isinstance(interests, list) or any(
            not isinstance(i, str) for i in interests
        ):
            fail(422, "invalid input")
        if any(i not in INTERESTS for i in interests):
            fail(422, "invalid interests")
        result["interests"] = list(interests)

    if "active" in value:
        if type(value["active"]) is not bool:
            fail(422, "invalid input")
        result["active"] = value["active"]

    return result


def owned(rid, user):
    record = records.get(rid)
    if record is None or record["owner"] != identity(user):
        fail(404, "not found")
    return record


def public(record):
    return {
        key: record[key]
        for key in ("id", "email", "name", "interests", "active")
    }


@app.post("/subscriptions", status_code=201)
def create(body: object = Body(...), x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    data = fields(body)
    global next_record
    rid = next_record
    next_record += 1
    records[rid] = {
        "id": rid,
        "owner": user,
        "interests": [],
        "active": True,
        **data,
    }
    log.info("subscription created id=%s", rid)
    return {"id": rid}


@app.get("/subscriptions/{rid}")
def detail(rid: int, x_user_id: str | None = Header(None)):
    record = owned(rid, x_user_id)
    log.info("subscription viewed id=%s", rid)
    return public(record)


@app.put("/subscriptions/{rid}")
def update(rid: int, body: object = Body(...), x_user_id: str | None = Header(None)):
    identity(x_user_id)
    record = records.get(rid)
    if record is None:
        fail(404, "not found")
    changes = fields(body, partial=True)
    record.update(changes)
    log.info("subscription updated id=%s", rid)
    return public(record)


@app.post("/subscriptions/{rid}/kits", status_code=201)
def create_kit(
    rid: int, body: object = Body(...), x_user_id: str | None = Header(None)
):
    record = owned(rid, x_user_id)
    data = object_body(body)
    if set(data) != {"items"} or not isinstance(data["items"], list) or not data["items"]:
        fail(422, "invalid input")

    items = []
    total = 0
    for item in data["items"]:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            fail(422, "invalid input")
        code = item["code"]
        qty = item["quantity"]
        if not isinstance(code, str):
            fail(422, "invalid input")
        if code not in PRICES:
            fail(422, "invalid code")
        if type(qty) is not int or qty <= 0:
            fail(422, "invalid input")
        items.append({"code": code, "quantity": qty})
        total += PRICES[code] * qty

    if not record["active"]:
        fail(409, "subscription inactive")

    global next_kit
    kid = next_kit
    next_kit += 1
    kit = {"id": kid, "subscription_id": rid, "items": items, "total": total}
    kits[kid] = kit
    log.info("kit created id=%s subscription=%s", kid, rid)
    return kit
