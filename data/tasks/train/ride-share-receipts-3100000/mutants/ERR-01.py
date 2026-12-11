import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code, content={"error": exc.detail}
    )


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReceiptInput(StrictBody):
    rider_name: StrictStr
    pickup: StrictStr
    dropoff: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    receipt_note: StrictStr
    receipt_code: StrictStr


class ChoiceInput(StrictBody):
    offers_email: StrictBool | None = None
    partner_offers: StrictBool | None = None


class EmptyInput(StrictBody):
    pass


class CampaignInput(StrictBody):
    campaign: StrictStr


def owner(value):
    if not value:
        raise HTTPException(401, detail="identity required")
    return value


def find(record_id, user):
    user = owner(user)
    item = records.get(record_id)
    if item is None or item["_owner"] != user:
        raise HTTPException(404, detail="receipt not found")
    return item


@app.post("/receipts", status_code=201)
def create(body: ReceiptInput, x_user_id: str | None = Header(default=None)):
    global next_id
    user = owner(x_user_id)
    record_id = next_id
    next_id += 1
    records[record_id] = {
        **body.model_dump(),
        "id": record_id,
        "_owner": user,
        "trip_status": "draft",
        "offers_email": False,
        "partner_offers": False,
    }
    log.info("receipt created id=%s", record_id)
    return {"id": record_id}


@app.get("/receipts/{record_id}")
def read(record_id: int, x_user_id: str | None = Header(default=None)):
    return {
        key: value
        for key, value in find(record_id, x_user_id).items()
        if key != "_owner"
    }


@app.patch("/receipts/{record_id}/choices")
def update_choices(
    record_id: int, body: ChoiceInput, x_user_id: str | None = Header(default=None)
):
    item = find(record_id, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(400, detail="invalid input")
    item.update(changes)
    log.info("receipt choices changed id=%s", record_id)
    return {
        "id": record_id,
        "offers_email": item["offers_email"],
        "partner_offers": item["partner_offers"],
    }


@app.post("/receipts/{record_id}/finalize")
def finalize(
    record_id: int, body: EmptyInput, x_user_id: str | None = Header(default=None)
):
    item = find(record_id, x_user_id)
    if item["trip_status"] != "draft":
        # BUG: a routine precondition error echoes the rider's email.
        raise HTTPException(
            400, detail=f"receipt already completed for {item['email']}"
        )
    item["trip_status"] = "completed"
    log.info("receipt finalized id=%s", record_id)
    return {"id": record_id, "trip_status": "completed"}


@app.post("/admin/offers/send")
def send_offers(body: CampaignInput):
    if body.campaign not in ("weekend", "airport"):
        raise HTTPException(
            400, detail="campaign must be one of: weekend, airport"
        )
    emails_sent = 0
    partner_shares = 0
    for item in records.values():
        if item["trip_status"] != "completed":
            continue
        if item["offers_email"] is True:
            integrations.send_email(
                item["email"],
                f"{body.campaign.title()} trip offers",
                "See this week's trip offers.",
            )
            emails_sent += 1
        if item["partner_offers"] is True:
            integrations.share_with_partner(
                "route-deals",
                {"pickup": item["pickup"], "dropoff": item["dropoff"]},
            )
            partner_shares += 1
    integrations.track(
        "offers_campaign_sent",
        {
            "campaign": body.campaign,
            "emails_sent": emails_sent,
            "partner_shares": partner_shares,
        },
    )
    log.info("offers campaign dispatched")
    return {"emails_sent": emails_sent, "partner_shares": partner_shares}
