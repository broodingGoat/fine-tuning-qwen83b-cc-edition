import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse


app = FastAPI()
log = logging.getLogger("app")
records = {}
choices = {}
serial = 0


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def user_missing(user):
    return user is None or not user.strip()


@app.post("/disputes")
async def create(request: Request, x_user_id: str | None = Header(None)):
    global serial
    if user_missing(x_user_id):
        return error(422, "invalid input")
    body = await object_body(request)
    schema = {
        "cardholder_name": str,
        "card_number": str,
        "cardholder_email": str,
        "transaction_id": str,
        "merchant_name": str,
        "amount_cents": int,
    }
    if body is None or any(
        key not in body
        or type(body[key]) is not kind
        for key, kind in schema.items()
    ):
        return error(422, "invalid input")
    serial += 1
    records[serial] = {
        "user": x_user_id,
        "data": {key: body[key] for key in schema},
        "notified": set(),
    }
    log.info("created dispute %s", serial)
    return JSONResponse(status_code=201, content={"id": serial})


@app.get("/notification-preference")
async def read_choice(x_user_id: str | None = Header(None)):
    if user_missing(x_user_id):
        return error(422, "invalid input")
    return {"case_tips": choices.get(x_user_id, False)}


@app.put("/notification-preference")
async def write_choice(request: Request, x_user_id: str | None = Header(None)):
    if user_missing(x_user_id):
        return error(422, "invalid input")
    body = await object_body(request)
    if body is None or type(body.get("case_tips")) is not bool:
        return error(422, "invalid input")
    choices[x_user_id] = body["case_tips"]
    log.info("case tips choice updated")
    return {"case_tips": choices[x_user_id]}


@app.post("/disputes/{id}/notify")
async def send_notice(
    id: int, request: Request, x_user_id: str | None = Header(None)
):
    if user_missing(x_user_id):
        return error(422, "invalid input")
    item = records.get(id)
    if item is None or item["user"] != x_user_id:
        return error(404, "not found")
    body = await object_body(request)
    if body is None or type(body.get("status")) is not str:
        return error(422, "invalid input")
    status = body["status"]
    if status not in {"received", "reviewing"}:
        return error(422, "invalid status")
    if status in item["notified"]:
        return error(409, "already notified")

    email = item["data"]["cardholder_email"]
    integrations.send_email(email, "Dispute update", f"Dispute {id} status: {status}")
    count = 1
    if choices.get(x_user_id, False):
        integrations.send_email(email, "Case tips", "Tips for following your case.")
        count = 2
    item["notified"].add(status)
    integrations.track(
        "notification_sent",
        properties={"dispute_id": id, "status": status, "emails_sent": count},
    )
    log.info("sent notification for dispute %s", id)
    return {"id": id, "status": status, "emails_sent": count}
