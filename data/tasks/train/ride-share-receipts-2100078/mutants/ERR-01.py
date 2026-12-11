import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
receipts = {}
preferences = {}
next_id = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def identity(user_id):
    return user_id if user_id else None


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(rid, user):
    row = receipts.get(rid)
    return row if row is not None and row["owner"] == user else None


@app.post("/receipts")
async def create_receipt(request: Request, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    body = await object_body(request)
    if user is None or body is None:
        return error(422, "invalid input")
    fields = ("rider_name", "pickup", "dropoff", "email", "fare_class")
    if any(type(body.get(field)) is not str for field in fields):
        return error(422, "invalid input")
    if body["fare_class"] not in ("standard", "business"):
        return error(400, "fare_class must be one of: standard, business")
    global next_id
    rid = next_id
    next_id += 1
    receipts[rid] = {field: body[field] for field in fields}
    receipts[rid].update(owner=user, sent=False)
    log.info("receipt created")
    return {"id": rid}


@app.get("/receipts/{id}")
def get_receipt(id: int, x_user_id: str | None = Header(default=None)):
    row = owned(id, identity(x_user_id))
    if row is None:
        return error(404, "receipt not found")
    return {key: value for key, value in row.items() if key != "owner"} | {"id": id}


@app.post("/receipts/{id}/send")
async def send_receipt(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    body = await object_body(request)
    if body is None:
        return error(422, "invalid input")
    row = owned(id, identity(x_user_id))
    if row is None:
        return error(404, "receipt not found")
    if row["sent"]:
        return error(400, f"receipt already sent to {row['email']}")
    integrations.send_email(row["email"], "Your trip receipt", f"Trip from {row['pickup']} to {row['dropoff']}")
    row["sent"] = True
    log.info("receipt sent")
    return {"id": id, "status": "sent"}


@app.get("/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(422, "invalid input")
    return {"offers_email": preferences.get(x_user_id, False)}


@app.post("/preferences")
async def set_preferences(request: Request, x_user_id: str | None = Header(default=None)):
    body = await object_body(request)
    if not identity(x_user_id) or body is None or type(body.get("offers_email")) is not bool:
        return error(422, "invalid input")
    preferences[x_user_id] = body["offers_email"]
    log.info("offers choice updated")
    return {"offers_email": preferences[x_user_id]}


@app.post("/offers/send")
async def send_offer(request: Request, x_user_id: str | None = Header(default=None)):
    body = await object_body(request)
    if not identity(x_user_id) or body is None:
        return error(422, "invalid input")
    matches = [(rid, row) for rid, row in receipts.items() if row["owner"] == x_user_id]
    if not matches:
        return error(400, "no receipt available")
    if not preferences.get(x_user_id, False):
        return {"status": "skipped"}
    row = max(matches, key=lambda pair: pair[0])[1]
    integrations.send_email(row["email"], "Trip offers", "See our latest trip offers.")
    log.info("offer sent")
    return {"status": "sent"}


@app.delete("/account")
def delete_account(x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(422, "invalid input")
    for rid in list(receipts):
        if receipts[rid]["owner"] == x_user_id:
            del receipts[rid]
    preferences.pop(x_user_id, None)
    log.info("account deleted")
    return {"id": x_user_id, "status": "deleted"}
