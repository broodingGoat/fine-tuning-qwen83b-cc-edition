import logging

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


logger = logging.getLogger("app")
app = FastAPI()
rows = {}
campaign_ids = set()
sequence = iter(range(1, 10**12))


@app.exception_handler(RequestValidationError)
async def validation_error(request, exception):
    return JSONResponse({"error": "invalid input"}, status_code=422)


class Signup(BaseModel):
    email: StrictStr
    name: StrictStr
    interests: list[StrictStr]


class Selection(BaseModel):
    newsletter_offers: StrictBool | None = None
    partner_offers: StrictBool | None = None


class CampaignRequest(BaseModel):
    campaign_id: StrictStr
    campaign_kind: StrictStr


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


def find_subscription(number, caller):
    entry = rows.get(number)
    if entry is None or entry["owner"] != caller:
        return None
    return entry


@app.post("/subscriptions")
def signup(body: Signup, caller: str = Header(alias="X-User-Id")):
    number = next(sequence)
    entry = body.model_dump()
    entry.update(
        {"owner": caller, "newsletter_offers": None, "partner_offers": None}
    )
    rows[number] = entry
    integrations.track("subscription_created", {"subscription_id": number})
    logger.debug("signup completed")
    return {"id": number}


@app.get("/subscriptions/{id}")
def subscription(id: int, caller: str = Header(alias="X-User-Id")):
    entry = find_subscription(id, caller)
    if entry is None:
        return failure(404, "subscription not found")
    logger.debug("subscription opened")
    return {
        key: (id if key == "id" else entry[key])
        for key in (
            "id",
            "email",
            "name",
            "interests",
            "newsletter_offers",
            "partner_offers",
        )
    }


@app.patch("/subscriptions/{id}/choices")
def select(id: int, body: Selection, caller: str = Header(alias="X-User-Id")):
    entry = find_subscription(id, caller)
    if entry is None:
        return failure(404, "subscription not found")
    entry.update(body.model_dump(exclude_unset=True))
    logger.debug("choices saved")
    return {
        "id": id,
        "newsletter_offers": entry["newsletter_offers"],
        "partner_offers": entry["partner_offers"],
    }


@app.post("/admin/campaigns")
def campaign(body: CampaignRequest):
    if body.campaign_kind not in {"weekly", "seasonal"}:
        return failure(400, "campaign_kind must be one of: weekly, seasonal")
    if body.campaign_id in campaign_ids:
        return failure(409, "campaign already run")

    counts = {"emails_sent": 0, "partner_shares": 0}
    for entry in rows.values():
        if entry.get("newsletter_offers") is True:
            integrations.send_email(
                to=entry["email"],
                subject="Newsletter offers",
                body="Explore this campaign's offers.",
            )
            counts["emails_sent"] += 1
        if entry.get("partner_offers") is True:
            offer_details = {
                "email": entry["email"],
                "interests": entry["interests"],
            }
            integrations.share_with_partner("BrightOffers", offer_details)
            counts["partner_shares"] += 1

    campaign_ids.add(body.campaign_id)
    integrations.track(
        "campaign_run", {"campaign_kind": body.campaign_kind, **counts}
    )
    logger.info("campaign completed")
    return {"campaign_id": body.campaign_id, **counts}
