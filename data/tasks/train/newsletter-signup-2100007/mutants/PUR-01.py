import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
subscriptions = {}
by_user = {}
preferences = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def text(value):
    return type(value) is str and bool(value.strip())


@app.post("/subscriptions", status_code=201)
async def create_subscription(
    request: Request, user: str | None = Header(None, alias="X-User-Id")
):
    global next_id
    if not text(user):
        return error(422, "invalid X-User-Id")
    data = await body_object(request)
    if data is None:
        return error(422, "invalid JSON")
    for field in ("email", "name", "digest_phone"):
        if not text(data.get(field)):
            return error(422, f"invalid {field}")
    interests = data.get("interests")
    if type(interests) is not list or not all(text(item) for item in interests):
        return error(422, "invalid interests")
    if user in by_user:
        return error(400, "subscription already exists")

    subscription_id = next_id
    next_id += 1
    record = {
        "id": subscription_id,
        "email": data["email"],
        "name": data["name"],
        "interests": list(interests),
        "digest_phone": data["digest_phone"],
    }
    subscriptions[subscription_id] = (user, record)
    by_user[user] = subscription_id
    integrations.send_email(record["email"], "Welcome to the newsletter", "Your subscription is active.")
    integrations.send_sms(record["digest_phone"], "Your newsletter subscription is active.")
    log.info("subscription created")
    return {"id": subscription_id}


@app.get("/subscriptions/{subscription_id}")
def get_subscription(
    subscription_id: int, user: str | None = Header(None, alias="X-User-Id")
):
    if not text(user):
        return error(422, "invalid X-User-Id")
    entry = subscriptions.get(subscription_id)
    if entry is None or entry[0] != user:
        return error(404, "subscription not found")
    log.info("subscription viewed")
    return entry[1].copy()


@app.put("/me/preferences")
async def set_preferences(
    request: Request, user: str | None = Header(None, alias="X-User-Id")
):
    if not text(user):
        return error(422, "invalid X-User-Id")
    data = await body_object(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return error(422, "invalid partner_offers")
    if user not in by_user:
        return error(404, "subscription not found")
    preferences[user] = data["partner_offers"]
    log.info("partner offer preference updated")
    return {"partner_offers": preferences[user]}


@app.post("/admin/partner-offers")
async def partner_offers(request: Request):
    data = await body_object(request)
    if data is None:
        return error(422, "invalid JSON")
    if not text(data.get("partner")):
        return error(422, "invalid partner")
    if data["partner"] not in ("northstar", "brightleaf"):
        return error(422, "invalid partner")
    if not text(data.get("campaign")):
        return error(422, "invalid campaign")
    sent = 0
    for owner, record in subscriptions.values():
        if preferences.get(owner) is True:
            integrations.share_with_partner(
                data["partner"],
                {
                    "email": record["email"],
                    "name": record["name"],
                    "interests": list(record["interests"]),
                    "digest_phone": record["digest_phone"],
                },
            )
            sent += 1
    integrations.track("partner_offers_dispatched", {"sent": sent})
    log.info("partner offer dispatch finished")
    return {"partner": data["partner"], "campaign": data["campaign"], "sent": sent}
