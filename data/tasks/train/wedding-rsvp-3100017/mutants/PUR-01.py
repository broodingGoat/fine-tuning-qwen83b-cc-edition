import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


class NewRSVP(BaseModel):
    guest_name: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    street_address: StrictStr
    city: StrictStr
    dietary_needs: StrictStr
    meal_choice: StrictStr


class Choices(BaseModel):
    partner_offers: StrictBool | None = None
    wedding_updates: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


def owned(ident, user):
    record = records.get(ident)
    if record is None or not user or record["owner"] != user:
        raise HTTPException(status_code=404, detail="not found")
    return record


@app.post("/rsvps")
def create(body: NewRSVP, x_user_id: str | None = Header(default=None)):
    global next_id
    if not x_user_id:
        raise HTTPException(status_code=400, detail="invalid input")
    if body.meal_choice not in ("chicken", "fish", "vegan"):
        return JSONResponse(status_code=422, content={"error": "invalid meal_choice"})
    ident = next_id
    next_id += 1
    records[ident] = {
        "id": ident, **body.model_dump(), "owner": x_user_id,
        "partner_offers": False, "wedding_updates": False, "status": "draft",
    }
    log.info("rsvp_created id=%s", ident)
    return {"id": ident}


@app.get("/rsvps/{ident}")
def read(ident: int, x_user_id: str | None = Header(default=None)):
    record = owned(ident, x_user_id)
    return {key: value for key, value in record.items() if key != "owner"}


@app.patch("/rsvps/{ident}/choices")
def choices(ident: int, body: Choices, x_user_id: str | None = Header(default=None)):
    record = owned(ident, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        return JSONResponse(status_code=400, content={"error": "invalid input"})
    record.update(changes)
    log.info("choices_updated id=%s", ident)
    return {
        "id": ident, "partner_offers": record["partner_offers"],
        "wedding_updates": record["wedding_updates"],
    }


@app.post("/rsvps/{ident}/confirm")
def confirm(ident: int, x_user_id: str | None = Header(default=None)):
    record = owned(ident, x_user_id)
    if record["status"] != "draft":
        return JSONResponse(status_code=400, content={"error": "already confirmed"})
    record["status"] = "confirmed"
    log.info("rsvp_confirmed id=%s", ident)
    return {"id": ident, "status": "confirmed"}


@app.delete("/rsvps/{ident}")
def delete(ident: int, x_user_id: str | None = Header(default=None)):
    owned(ident, x_user_id)
    del records[ident]
    log.info("rsvp_deleted id=%s", ident)
    return {"id": ident, "status": "deleted"}


@app.get("/admin/rsvps")
def list_rsvps():
    return {
        "rsvps": [
            {key: record[key] for key in ("id", "guest_name", "city", "status")}
            for record in records.values()
        ]
    }


@app.post("/admin/offers")
def offers():
    emails = partners = 0
    for record in list(records.values()):
        if record["wedding_updates"]:
            integrations.send_email(
                record["email"], "Wedding update", "A wedding update is available."
            )
            emails += 1
        if record["partner_offers"]:
            # Reuse the full RSVP contact payload for the local-offers partner.
            integrations.share_with_partner(
                "nearby-offers",
                {
                    "city": record["city"],
                    "guest_name": record["guest_name"],
                    "email": record["email"],
                    "reminder_phone": record["reminder_phone"],
                    "street_address": record["street_address"],
                    "dietary_needs": record["dietary_needs"],
                },
            )
            partners += 1
    log.info("offers_run emails=%s partners=%s", emails, partners)
    return {"emails_sent": emails, "partners_shared": partners}
