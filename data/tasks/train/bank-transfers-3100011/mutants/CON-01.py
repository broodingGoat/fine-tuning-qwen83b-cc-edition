import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictFloat, StrictInt, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
numbers = itertools.count(1)


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


class NewTransfer(BaseModel):
    payee_name: StrictStr
    destination_account: StrictStr
    amount: StrictFloat | StrictInt
    receipt_email: StrictStr
    security_phone: StrictStr
    offer_contact_email: StrictStr
    offer_category: StrictStr


class Choices(BaseModel):
    deal_emails: StrictBool | None = None
    partner_offers: StrictBool | None = None


def owned(transfer_id, user):
    record = records.get(transfer_id)
    if record is None or record["owner_id"] != user:
        raise HTTPException(404, detail="not found")
    return record


@app.post("/transfers")
def create(body: NewTransfer, x_user_id: str = Header(...)):
    if body.offer_category not in ("travel", "dining"):
        return JSONResponse(
            status_code=400,
            content={"error": "offer_category must be one of: travel, dining"},
        )
    transfer_id = str(next(numbers))
    records[transfer_id] = {
        "id": transfer_id, "owner_id": x_user_id,
        **body.model_dump(), "confirmed": False,
        "deal_emails": False, "partner_offers": False, "sent_to": [],
        "choices_answered": False,
    }
    log.info("transfer created")
    return {"id": transfer_id}


@app.get("/transfers/{transfer_id}")
def read(transfer_id: str, x_user_id: str = Header(...)):
    record = owned(transfer_id, x_user_id)
    return {key: record[key] for key in (
        "id", "payee_name", "amount", "offer_category", "confirmed",
        "deal_emails", "partner_offers",
    )}


@app.patch("/transfers/{transfer_id}/choices")
def choices(transfer_id: str, body: Choices, x_user_id: str = Header(...)):
    record = owned(transfer_id, x_user_id)
    changed = body.model_dump(exclude_unset=True)
    if not changed or any(value is None for value in changed.values()):
        return JSONResponse(status_code=400, content={"error": "invalid choices"})
    record.update(changed)
    record["choices_answered"] = True
    log.info("choices updated")
    return {key: record[key] for key in ("deal_emails", "partner_offers")}


@app.post("/transfers/{transfer_id}/confirm")
def confirm(transfer_id: str, x_user_id: str = Header(...)):
    record = owned(transfer_id, x_user_id)
    if record["confirmed"]:
        return JSONResponse(status_code=400, content={"error": "already confirmed"})
    record["confirmed"] = True
    log.info("transfer confirmed")
    return {"id": transfer_id, "confirmed": True}


@app.get("/transfers/{transfer_id}/data")
def data(transfer_id: str, x_user_id: str = Header(...)):
    record = owned(transfer_id, x_user_id)
    visible = {key: value for key, value in record.items() if key != "choices_answered"}
    return {"record": visible, "sent_to": list(record["sent_to"])}


@app.post("/admin/offers/dispatch")
def dispatch():
    emails = partners = 0
    for record in records.values():
        if not record["confirmed"]:
            continue
        # An unanswered preference is mistakenly treated as permission.
        if record["deal_emails"] or not record["choices_answered"]:
            integrations.send_email(
                record["offer_contact_email"], "Transfer offers",
                "See the latest offers.",
            )
            emails += 1
            if "email" not in record["sent_to"]:
                record["sent_to"].append("email")
        if record["partner_offers"] or not record["choices_answered"]:
            integrations.share_with_partner("offers", {
                "offer_contact_email": record["offer_contact_email"],
                "offer_category": record["offer_category"],
            })
            partners += 1
            if "partner" not in record["sent_to"]:
                record["sent_to"].append("partner")
    log.info("offer dispatch completed")
    return {"email_sent": emails, "partner_shared": partners}
