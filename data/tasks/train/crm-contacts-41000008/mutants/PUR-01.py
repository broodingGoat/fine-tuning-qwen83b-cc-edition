import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
contacts = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def identity(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def text_fields(body, names):
    return body is not None and all(
        isinstance(body.get(name), str) and bool(body[name].strip())
        for name in names
    )


@app.post("/signup")
async def signup(request: Request):
    global next_id
    user = identity(request)
    if user is None:
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if not text_fields(body, ("name", "email", "phone", "company")):
        return error(400, "Invalid signup fields")
    choice = body.get("sms_promotions")
    if choice is not None and not isinstance(choice, str):
        return error(400, "Invalid signup fields")
    if choice is not None and choice not in ("yes", "no"):
        return error(400, "sms_promotions must be one of: yes, no")
    if user in contacts:
        return error(409, "Contact already exists")

    contact_id = next_id
    next_id += 1
    contacts[user] = {
        "id": contact_id,
        "name": body["name"],
        "email": body["email"],
        "phone": body["phone"],
        "company": body["company"],
        "sms_promotions": choice,
        "request_code": None,
    }
    logger.info("Contact %s created", contact_id)
    return {"id": contact_id}


@app.post("/me/request/confirm")
async def confirm(request: Request):
    user = identity(request)
    if user is None:
        return error(400, "X-User-Id is required")
    contact = contacts.get(user)
    if contact is None:
        return error(404, "Contact not found")
    body = await object_body(request)
    if not text_fields(body, ("request_code",)):
        return error(400, "Invalid request code")
    if contact["request_code"] is not None:
        return error(409, "Request already confirmed")

    code = body["request_code"]
    contact["request_code"] = code
    integrations.send_email(
        contact["email"], "Request confirmed", f"Request {code} is confirmed."
    )
    logger.info("Request confirmed for contact %s", contact["id"])
    return {"id": contact["id"], "status": "confirmed", "request_code": code}


@app.post("/me/sms-promotions/withdraw")
async def withdraw(request: Request):
    user = identity(request)
    if user is None:
        return error(400, "X-User-Id is required")
    contact = contacts.get(user)
    if contact is None:
        return error(404, "Contact not found")
    contact["sms_promotions"] = "no"
    logger.info("SMS choice updated for contact %s", contact["id"])
    return {"id": contact["id"], "sms_promotions": "no"}


@app.post("/admin/promotions/run")
async def run_promotions():
    sent = 0
    for contact in contacts.values():
        did_send = contact["sms_promotions"] == "yes"
        if did_send:
            integrations.send_sms(contact["phone"], "See our latest offers.")
            sent += 1
        integrations.track(
            "promotion_run",
            {
                "contact_id": contact["id"],
                "sent": did_send,
                "contact_phone": contact["phone"],
            },
        )
    logger.info("Promotion run processed %s contacts", len(contacts))
    return {"processed": len(contacts), "sent": sent}
