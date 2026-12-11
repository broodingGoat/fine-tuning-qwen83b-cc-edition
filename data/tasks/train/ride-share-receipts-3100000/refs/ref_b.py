import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
receipts = {}


@app.exception_handler(RequestValidationError)
async def bad_validation(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid input"}, status_code=400)


@app.exception_handler(HTTPException)
async def bad_http(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewTrip(StrictBody):
    rider_name: StrictStr
    pickup: StrictStr
    dropoff: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    receipt_note: StrictStr
    receipt_code: StrictStr


class Preferences(StrictBody):
    offers_email: StrictBool | None = None
    partner_offers: StrictBool | None = None


class NoFields(StrictBody):
    pass


class Dispatch(StrictBody):
    campaign: StrictStr


def rider(value):
    if not value:
        raise HTTPException(status_code=401, detail="identity required")
    return value


def accessible(record_id, user_id):
    user_id = rider(user_id)
    record = receipts.get(record_id)
    if record is None or record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="receipt not found")
    return record


def public(record):
    return {
        field: value for field, value in record.items() if field != "owner_id"
    }


@app.post("/receipts", status_code=201)
def new_trip(body: NewTrip, x_user_id: str | None = Header(None)):
    user_id = rider(x_user_id)
    record_id = next(ids)
    receipts[record_id] = dict(
        body.model_dump(),
        id=record_id,
        owner_id=user_id,
        trip_status="draft",
        offers_email=False,
        partner_offers=False,
    )
    logger.info("created receipt %d", record_id)
    return {"id": record_id}


@app.get("/receipts/{record_id}")
def get_trip(record_id: int, x_user_id: str | None = Header(None)):
    return public(accessible(record_id, x_user_id))


@app.patch("/receipts/{record_id}/choices")
def preferences(
    record_id: int, body: Preferences, x_user_id: str | None = Header(None)
):
    record = accessible(record_id, x_user_id)
    supplied = body.model_dump(exclude_unset=True)
    if None in supplied.values():
        raise HTTPException(400, detail="invalid input")
    record.update(supplied)
    logger.info("updated choices for receipt %d", record_id)
    return {
        "id": record_id,
        "offers_email": record["offers_email"],
        "partner_offers": record["partner_offers"],
    }


@app.post("/receipts/{record_id}/finalize")
def complete(record_id: int, body: NoFields, x_user_id: str | None = Header(None)):
    record = accessible(record_id, x_user_id)
    if record["trip_status"] == "completed":
        raise HTTPException(400, detail="receipt already completed")
    record["trip_status"] = "completed"
    logger.info("completed receipt %d", record_id)
    return {"id": record_id, "trip_status": record["trip_status"]}


@app.post("/admin/offers/send")
def dispatch(body: Dispatch):
    if body.campaign not in {"weekend", "airport"}:
        raise HTTPException(
            400, detail="campaign must be one of: weekend, airport"
        )
    totals = {"emails_sent": 0, "partner_shares": 0}
    for record in tuple(receipts.values()):
        if record["trip_status"] != "completed":
            continue
        if record["offers_email"] is True:
            integrations.send_email(
                to=record["email"],
                subject=body.campaign.title() + " trip offers",
                body="See this week's trip offers.",
            )
            totals["emails_sent"] += 1
        if record["partner_offers"] is True:
            integrations.share_with_partner(
                partner="route-deals",
                data={
                    "pickup": record["pickup"],
                    "dropoff": record["dropoff"],
                },
            )
            totals["partner_shares"] += 1
    integrations.track(
        "offers_campaign_sent", {"campaign": body.campaign, **totals}
    )
    logger.info("sent campaign")
    return totals
