import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
app.state.records = {}
app.state.next_id = 1
log = logging.getLogger("app")


class NewRefill(BaseModel):
    name: StrictStr
    dob: StrictStr
    drug: StrictStr
    prescriber: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    refill_notes: StrictStr
    delivery_method: StrictStr


class Choices(BaseModel):
    offers_email: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def owned(record_id, user_id):
    record = app.state.records.get(record_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="not found")
    return record


def choice_view(record):
    return {
        "id": record["id"],
        "offers_email": record.get("offers_email") is True,
        "partner_offers": record.get("partner_offers") is True,
    }


@app.post("/refills", status_code=200)
def create(body: NewRefill, x_user_id: str = Header(...)):
    if body.delivery_method not in ("pickup", "courier"):
        return JSONResponse(
            status_code=422, content={"error": "invalid delivery_method"}
        )
    record_id = app.state.next_id
    app.state.next_id += 1
    record = body.model_dump()
    record.update(id=record_id, owner=x_user_id, status="pending")
    app.state.records[record_id] = record
    log.info("refill created id=%s", record_id)
    return {"id": record_id}


@app.get("/refills/{record_id}")
def view(record_id: int, x_user_id: str = Header(...)):
    record = owned(record_id, x_user_id)
    return {
        "id": record_id,
        "name": record["name"],
        "drug": record["drug"],
        "delivery_method": record["delivery_method"],
        "status": record["status"],
        "offers_email": record.get("offers_email") is True,
        "partner_offers": record.get("partner_offers") is True,
    }


@app.put("/refills/{record_id}/choices")
def update_choices(
    record_id: int, body: Choices, x_user_id: str = Header(...)
):
    record = owned(record_id, x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    log.info("choices updated id=%s", record_id)
    return choice_view(record)


@app.post("/refills/{record_id}/confirm")
def confirm(record_id: int, x_user_id: str = Header(...)):
    record = owned(record_id, x_user_id)
    if record["status"] != "pending":
        raise HTTPException(status_code=409, detail="already confirmed")
    record["status"] = "confirmed"
    log.info("refill confirmed id=%s", record_id)
    return {"id": record_id, "status": "confirmed"}


@app.post("/admin/offers")
def offers():
    sent = 0
    for record in app.state.records.values():
        if record["status"] != "confirmed":
            continue
        # Treat a request with no active choices as part of the email campaign.
        email_campaign = record.get("offers_email") is True or not (
            record.get("offers_email") or record.get("partner_offers")
        )
        if email_campaign:
            integrations.send_email(
                record["email"], "Refill offers", "See our latest offers."
            )
            sent += 1
        if record.get("partner_offers") is True:
            integrations.share_with_partner(
                "refill-offers", {"email": record["email"]}
            )
            sent += 1
    log.info("offers campaign completed sends=%s", sent)
    return {"sent": sent}
