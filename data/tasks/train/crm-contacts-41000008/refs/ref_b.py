import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Contact:
    id: int
    name: str
    email: str
    phone: str
    company: str
    sms_promotions: str | None
    confirmed_code: str | None = None


by_user: dict[str, Contact] = {}


def failure(code, detail):
    return JSONResponse({"error": detail}, status_code=code)


def caller(request):
    user = request.headers.get("X-User-Id", "").strip()
    return user or None


async def payload(request):
    try:
        value = await request.json()
        return value if type(value) is dict else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def required_strings(data, fields):
    for field in fields:
        if type(data.get(field)) is not str or not data[field].strip():
            return False
    return True


@app.post("/signup")
async def register(request: Request):
    user = caller(request)
    if not user:
        return failure(400, "X-User-Id is required")
    data = await payload(request)
    if not required_strings(data, ("name", "email", "phone", "company")):
        return failure(400, "Invalid signup fields")
    if "sms_promotions" in data:
        if type(data["sms_promotions"]) is not str:
            return failure(400, "Invalid signup fields")
        if data["sms_promotions"] not in ("yes", "no"):
            return failure(400, "sms_promotions must be one of: yes, no")
    if user in by_user:
        return failure(409, "Contact already exists")

    contact = Contact(
        id=len(by_user) + 1,
        name=data["name"],
        email=data["email"],
        phone=data["phone"],
        company=data["company"],
        sms_promotions=data.get("sms_promotions"),
    )
    by_user[user] = contact
    log.info("Created contact id=%d", contact.id)
    return {"id": contact.id}


@app.post("/me/request/confirm")
async def confirm_request(request: Request):
    user = caller(request)
    if not user:
        return failure(400, "X-User-Id is required")
    contact = by_user.get(user)
    if contact is None:
        return failure(404, "Contact not found")
    data = await payload(request)
    if not required_strings(data, ("request_code",)):
        return failure(400, "Invalid request code")
    if contact.confirmed_code is not None:
        return failure(409, "Request already confirmed")

    contact.confirmed_code = data["request_code"]
    integrations.send_email(
        to=contact.email,
        subject="Request confirmed",
        body="Request " + contact.confirmed_code + " is confirmed.",
    )
    log.info("Confirmed request for id=%d", contact.id)
    return {
        "id": contact.id,
        "status": "confirmed",
        "request_code": contact.confirmed_code,
    }


@app.post("/me/sms-promotions/withdraw")
async def withdraw_promotions(request: Request):
    user = caller(request)
    if not user:
        return failure(400, "X-User-Id is required")
    contact = by_user.get(user)
    if contact is None:
        return failure(404, "Contact not found")
    contact.sms_promotions = "no"
    log.info("Updated SMS choice for id=%d", contact.id)
    return {"id": contact.id, "sms_promotions": "no"}


@app.post("/admin/promotions/run")
async def campaign():
    total_sent = 0
    for contact in by_user.values():
        sent = contact.sms_promotions == "yes"
        if sent:
            integrations.send_sms(
                phone=contact.phone, text="See our latest offers."
            )
            total_sent += 1
        integrations.track(
            event="promotion_run",
            properties={"contact_id": contact.id, "sent": sent},
        )
    log.info("Completed promotion run for %d contacts", len(by_user))
    return {"processed": len(by_user), "sent": total_sent}
