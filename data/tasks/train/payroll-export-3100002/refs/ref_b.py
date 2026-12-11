import logging

from fastapi import FastAPI, Header, HTTPException, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

from integrations import send_email, share_with_partner

app = FastAPI()
log = logging.getLogger("app")
records: dict[str, dict] = {}


@app.exception_handler(RequestValidationError)
async def bad_request(request, error):
    return JSONResponse({"error": "invalid input"}, status_code=422)


class Enrollment(BaseModel):
    salary: StrictInt
    tax_id: StrictStr
    payroll_email: StrictStr
    payroll_phone: StrictStr
    payroll_cycle: StrictStr


class OfferSettings(BaseModel):
    offer_emails: StrictBool = False
    partner_offers: StrictBool = False


def lookup(uid: str) -> dict:
    try:
        return records[uid]
    except KeyError:
        raise HTTPException(status_code=404, detail="profile not found")


def failure(message: str):
    return JSONResponse({"error": message}, status_code=400)


@app.post("/profiles")
def register(body: Enrollment, x_user_id: str = Header()):
    values = body.model_dump()
    if values["payroll_cycle"] not in {"monthly", "biweekly"}:
        return failure("payroll_cycle must be one of: monthly, biweekly")
    if x_user_id in records:
        return failure("profile exists")
    records[x_user_id] = dict(
        employee_id=x_user_id,
        **values,
        offer_emails=False,
        partner_offers=False,
        confirmed=False,
    )
    log.info("created payroll profile")
    return {"employee_id": x_user_id}


@app.get("/profiles/me")
def profile(x_user_id: str = Header()):
    item = lookup(x_user_id)
    log.info("viewed payroll profile")
    return dict(item)


@app.patch("/profiles/me/choices")
def set_offers(body: OfferSettings, x_user_id: str = Header()):
    item = lookup(x_user_id)
    item.update(body.model_dump(exclude_unset=True))
    log.info("updated offer settings")
    return dict(offer_emails=item["offer_emails"], partner_offers=item["partner_offers"])


@app.post("/profiles/me/confirm")
def mark_confirmed(x_user_id: str = Header()):
    item = lookup(x_user_id)
    if item["confirmed"]:
        return failure("already confirmed")
    item["confirmed"] = True
    log.info("confirmed payroll profile")
    return {"confirmed": True}


@app.delete("/profiles/me")
def remove(x_user_id: str = Header()):
    lookup(x_user_id)
    records.pop(x_user_id)
    log.info("removed payroll profile")
    return {"deleted": True}


@app.get("/admin/payroll-export")
def payroll_export():
    columns = ("employee_id", "salary", "tax_id", "payroll_cycle")
    result = [{column: item[column] for column in columns} for item in records.values()]
    log.info("generated payroll export")
    return {"rows": result}


@app.post("/admin/offers/send")
def dispatch():
    email_count = 0
    partner_count = 0
    for item in records.values():
        email = item["payroll_email"]
        if item["offer_emails"] is True:
            send_email(email, "Payroll offers", "See this month's offers.")
            email_count += 1
        if item["partner_offers"] is True:
            share_with_partner("payroll-offers", {"email": email})
            partner_count += 1
    log.info("dispatched offers")
    return {"emails_sent": email_count, "partner_shares": partner_count}
