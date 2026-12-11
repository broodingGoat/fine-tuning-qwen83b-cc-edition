import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
members = {}
records = {}


def fail(code, description):
    return JSONResponse({"error": description}, status_code=code)


async def object_from(request):
    try:
        parsed = await request.json()
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, UnicodeDecodeError):
        pass
    return None


def nonempty_string(value):
    return isinstance(value, str) and bool(value.strip())


def identity_or_error(identity):
    if not nonempty_string(identity):
        return fail(422, "invalid X-User-Id")
    return None


@app.post("/subscriptions", status_code=201)
async def subscribe(
    request: Request, identity: str | None = Header(None, alias="X-User-Id")
):
    invalid_identity = identity_or_error(identity)
    if invalid_identity is not None:
        return invalid_identity
    payload = await object_from(request)
    if payload is None:
        return fail(422, "invalid JSON")
    for key in ("email", "name", "digest_phone"):
        if not nonempty_string(payload.get(key)):
            return fail(422, f"invalid {key}")
    topics = payload.get("interests")
    if not isinstance(topics, list) or any(
        not nonempty_string(topic) for topic in topics
    ):
        return fail(422, "invalid interests")
    if identity in members:
        return fail(400, "subscription already exists")

    number = next(numbers)
    records[number] = {
        "id": number,
        "owner": identity,
        "email": payload["email"],
        "name": payload["name"],
        "interests": topics[:],
        "digest_phone": payload["digest_phone"],
    }
    members[identity] = {"number": number, "partner_offers": False}
    integrations.send_email(
        payload["email"], "Welcome to the newsletter", "Your subscription is active."
    )
    integrations.send_sms(
        payload["digest_phone"], "Your newsletter subscription is active."
    )
    logger.info("new subscription accepted")
    return {"id": number}


@app.get("/subscriptions/{subscription_id}")
def subscription(
    subscription_id: int,
    identity: str | None = Header(None, alias="X-User-Id"),
):
    invalid_identity = identity_or_error(identity)
    if invalid_identity is not None:
        return invalid_identity
    record = records.get(subscription_id)
    if record is None or record["owner"] != identity:
        return fail(404, "subscription not found")
    logger.info("subscription displayed")
    return {
        key: record[key]
        for key in ("id", "email", "name", "interests", "digest_phone")
    }


@app.put("/me/preferences")
async def preference(
    request: Request, identity: str | None = Header(None, alias="X-User-Id")
):
    invalid_identity = identity_or_error(identity)
    if invalid_identity is not None:
        return invalid_identity
    payload = await object_from(request)
    if payload is None or type(payload.get("partner_offers")) is not bool:
        return fail(422, "invalid partner_offers")
    member = members.get(identity)
    if member is None:
        return fail(404, "subscription not found")
    member["partner_offers"] = payload["partner_offers"]
    logger.info("partner offer preference saved")
    return {"partner_offers": member["partner_offers"]}


@app.post("/admin/partner-offers")
async def send_offers(request: Request):
    payload = await object_from(request)
    if payload is None:
        return fail(422, "invalid JSON")
    partner = payload.get("partner")
    if partner not in ("northstar", "brightleaf") or type(partner) is not str:
        return fail(422, "invalid partner")
    campaign = payload.get("campaign")
    if not nonempty_string(campaign):
        return fail(422, "invalid campaign")

    selected = (
        record
        for record in records.values()
        if members[record["owner"]]["partner_offers"] is True
    )
    count = 0
    for record in selected:
        offer_details = {
            key: record[key] for key in ("email", "name", "interests")
        }
        integrations.share_with_partner(partner, offer_details)
        count += 1
    integrations.track("partner_offers_dispatched", {"sent": count})
    logger.info("partner offer campaign dispatched")
    return {"partner": partner, "campaign": campaign, "sent": count}
