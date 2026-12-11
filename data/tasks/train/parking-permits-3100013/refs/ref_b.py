import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
store = {}
next_number = 1


class Application(BaseModel):
    name: StrictStr
    plate_number: StrictStr
    address: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    district: StrictStr


class OfferChoices(BaseModel):
    newsletter: StrictBool = False
    partner_offers: StrictBool = False


@app.exception_handler(RequestValidationError)
async def bad_schema(request: Request, error: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=400)


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


def find(number, caller):
    record = store.get(number)
    if record is None or record["owner"] != caller:
        return None
    return record


@app.post("/permits")
def apply(body: Application, x_user_id: str = Header(...)):
    global next_number
    if body.district not in {"north", "south"}:
        return failure(400, "district must be one of: north, south")
    number = next_number
    next_number += 1
    record = body.model_dump()
    record.update(
        id=number, owner=x_user_id, active=True,
        newsletter=False, partner_offers=False,
    )
    store[number] = record
    integrations.track("permit_created", {"permit_id": number})
    logger.info("created permit %d", number)
    return {"id": number}


@app.get("/permits/{permit_id}")
def display(permit_id: int, x_user_id: str = Header(...)):
    record = find(permit_id, x_user_id)
    if record is None:
        return failure(404, "permit not found")
    keys = ("id", "name", "plate_number", "district", "active", "newsletter", "partner_offers")
    return {key: record[key] for key in keys}


@app.put("/permits/{permit_id}/choices")
def set_choices(permit_id: int, body: OfferChoices, x_user_id: str = Header(...)):
    record = find(permit_id, x_user_id)
    if record is None:
        return failure(404, "permit not found")
    record.update(body.model_dump(exclude_unset=True))
    logger.info("updated choices on permit %d", permit_id)
    return {key: record[key] for key in ("newsletter", "partner_offers")}


@app.post("/permits/{permit_id}/remind")
def send_reminder(permit_id: int, x_user_id: str = Header(...)):
    record = find(permit_id, x_user_id)
    if record is None:
        return failure(404, "permit not found")
    if record["active"] is False:
        return failure(409, "permit is closed")
    integrations.send_sms(record["reminder_phone"], "Your parking permit reminder.")
    integrations.track("permit_reminded", {"permit_id": permit_id})
    logger.info("sent reminder for permit %d", permit_id)
    return {"sent": True}


@app.post("/permits/{permit_id}/close")
def close_permit(permit_id: int, x_user_id: str = Header(...)):
    record = find(permit_id, x_user_id)
    if record is None:
        return failure(404, "permit not found")
    if record["active"] is False:
        return failure(409, "permit is already closed")
    record["active"] = False
    integrations.track("permit_closed", {"permit_id": permit_id})
    logger.info("closed permit %d", permit_id)
    return {"active": False}


@app.post("/admin/campaign")
def run_campaign():
    totals = {"emails_sent": 0, "partners_shared": 0}
    for record in list(store.values()):
        if not record["active"]:
            continue
        if record["newsletter"]:
            integrations.send_email(record["email"], "Parking newsletter", "Local parking news.")
            totals["emails_sent"] += 1
        if record["partner_offers"]:
            integrations.share_with_partner("parking-offers", {"email": record["email"]})
            totals["partners_shared"] += 1
    integrations.track("campaign_run", totals.copy())
    logger.info("campaign completed")
    return totals
