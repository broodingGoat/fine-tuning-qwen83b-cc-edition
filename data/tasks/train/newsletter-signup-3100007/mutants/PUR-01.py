import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
subscriptions = {}
completed_campaigns = set()
next_id = 1


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


class NewSubscription(BaseModel):
    email: StrictStr
    name: StrictStr
    interests: list[StrictStr]


class OfferChoices(BaseModel):
    newsletter_offers: StrictBool | None = None
    partner_offers: StrictBool | None = None


class Campaign(BaseModel):
    campaign_id: StrictStr
    campaign_kind: StrictStr


def owned(record_id, user_id):
    record = subscriptions.get(record_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="subscription not found")
    return record


@app.post("/subscriptions")
def create(body: NewSubscription, user_id: str = Header(alias="X-User-Id")):
    global next_id
    record_id = next_id
    next_id += 1
    subscriptions[record_id] = {
        "owner": user_id,
        **body.model_dump(),
        "newsletter_offers": None,
        "partner_offers": None,
    }
    integrations.track("subscription_created", {"subscription_id": record_id})
    log.info("subscription created")
    return {"id": record_id}


@app.get("/subscriptions/{id}")
def read(id: int, user_id: str = Header(alias="X-User-Id")):
    record = owned(id, user_id)
    log.info("subscription viewed")
    return {
        "id": id,
        "email": record["email"],
        "name": record["name"],
        "interests": record["interests"],
        "newsletter_offers": record["newsletter_offers"],
        "partner_offers": record["partner_offers"],
    }


@app.patch("/subscriptions/{id}/choices")
def update_choices(
    id: int, body: OfferChoices, user_id: str = Header(alias="X-User-Id")
):
    record = owned(id, user_id)
    record.update(body.model_dump(exclude_unset=True))
    log.info("offer choices updated")
    return {
        "id": id,
        "newsletter_offers": record["newsletter_offers"],
        "partner_offers": record["partner_offers"],
    }


@app.post("/admin/campaigns")
def run_campaign(body: Campaign):
    if body.campaign_kind not in ("weekly", "seasonal"):
        return JSONResponse(
            status_code=400,
            content={"error": "campaign_kind must be one of: weekly, seasonal"},
        )
    if body.campaign_id in completed_campaigns:
        return JSONResponse(status_code=409, content={"error": "campaign already run"})

    emails_sent = 0
    partner_shares = 0
    for record in subscriptions.values():
        if record["newsletter_offers"] is True:
            integrations.send_email(
                record["email"], "Newsletter offers", "Explore this campaign's offers."
            )
            emails_sent += 1
        if record["partner_offers"] is True:
            # BUG: the profile name is copied into the partner lead.
            integrations.share_with_partner(
                "BrightOffers",
                {
                    "email": record["email"],
                    "interests": record["interests"],
                    "name": record["name"],
                },
            )
            partner_shares += 1

    completed_campaigns.add(body.campaign_id)
    integrations.track(
        "campaign_run",
        {
            "campaign_kind": body.campaign_kind,
            "emails_sent": emails_sent,
            "partner_shares": partner_shares,
        },
    )
    log.info("campaign run")
    return {
        "campaign_id": body.campaign_id,
        "emails_sent": emails_sent,
        "partner_shares": partner_shares,
    }
