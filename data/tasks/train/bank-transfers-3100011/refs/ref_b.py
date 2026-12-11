import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictFloat, StrictInt, StrictStr

from integrations import send_email, share_with_partner

app = FastAPI()
logger = logging.getLogger("app")
ledger = []


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    return JSONResponse({"error": "invalid input"}, status_code=400)


class TransferInput(BaseModel):
    payee_name: StrictStr
    destination_account: StrictStr
    amount: StrictFloat | StrictInt
    receipt_email: StrictStr
    security_phone: StrictStr
    offer_contact_email: StrictStr
    offer_category: StrictStr


class PreferenceInput(BaseModel):
    deal_emails: StrictBool | None = None
    partner_offers: StrictBool | None = None


def find(transfer_id, owner):
    for entry in ledger:
        if entry["id"] == transfer_id and entry["owner_id"] == owner:
            return entry
    raise HTTPException(status_code=404, detail="not found")


def fail(message):
    return JSONResponse({"error": message}, status_code=400)


@app.post("/transfers")
def add_transfer(body: TransferInput, x_user_id: str = Header(...)):
    if body.offer_category not in {"travel", "dining"}:
        return fail("offer_category must be one of: travel, dining")
    entry = body.model_dump()
    entry.update({
        "id": uuid.uuid4().hex,
        "owner_id": x_user_id,
        "confirmed": False,
        "deal_emails": False,
        "partner_offers": False,
        "sent_to": [],
    })
    ledger.append(entry)
    logger.info("created transfer")
    return {"id": entry["id"]}


@app.get("/transfers/{transfer_id}")
def transfer(transfer_id: str, x_user_id: str = Header(...)):
    entry = find(transfer_id, x_user_id)
    wanted = (
        "id", "payee_name", "amount", "offer_category",
        "confirmed", "deal_emails", "partner_offers",
    )
    return {field: entry[field] for field in wanted}


@app.patch("/transfers/{transfer_id}/choices")
def change_choices(
    transfer_id: str, body: PreferenceInput, x_user_id: str = Header(...)
):
    entry = find(transfer_id, x_user_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates or None in updates.values():
        return fail("invalid choices")
    entry.update(updates)
    logger.info("updated choices")
    return {
        "deal_emails": entry["deal_emails"],
        "partner_offers": entry["partner_offers"],
    }


@app.post("/transfers/{transfer_id}/confirm")
def confirm_transfer(transfer_id: str, x_user_id: str = Header(...)):
    entry = find(transfer_id, x_user_id)
    if entry["confirmed"]:
        return fail("already confirmed")
    entry["confirmed"] = True
    logger.info("confirmed transfer")
    return {"id": entry["id"], "confirmed": True}


@app.get("/transfers/{transfer_id}/data")
def transfer_data(transfer_id: str, x_user_id: str = Header(...)):
    entry = find(transfer_id, x_user_id)
    return {"record": entry.copy(), "sent_to": entry["sent_to"][:]}


@app.post("/admin/offers/dispatch")
def send_offers():
    email_count = 0
    partner_count = 0
    for entry in ledger:
        if not entry["confirmed"]:
            continue
        address = entry["offer_contact_email"]
        if entry["deal_emails"]:
            send_email(address, "Transfer offers", "See the latest offers.")
            email_count += 1
            if "email" not in entry["sent_to"]:
                entry["sent_to"].append("email")
        if entry["partner_offers"]:
            share_with_partner("offers", {
                "offer_contact_email": address,
                "offer_category": entry["offer_category"],
            })
            partner_count += 1
            if "partner" not in entry["sent_to"]:
                entry["sent_to"].append("partner")
    logger.info("dispatched offers")
    return {"email_sent": email_count, "partner_shared": partner_count}
