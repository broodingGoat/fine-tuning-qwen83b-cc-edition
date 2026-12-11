import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
profiles = {}


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


class NewProfile(BaseModel):
    salary: StrictInt
    tax_id: StrictStr
    payroll_email: StrictStr
    payroll_phone: StrictStr
    payroll_cycle: StrictStr


class Choices(BaseModel):
    offer_emails: StrictBool = False
    partner_offers: StrictBool = False


def current(employee_id):
    record = profiles.get(employee_id)
    if record is None or record.get("_deleted"):
        raise HTTPException(404, detail="profile not found")
    return record


@app.post("/profiles")
def create(body: NewProfile, x_user_id: str = Header()):
    if body.payroll_cycle not in ("monthly", "biweekly"):
        return JSONResponse(
            status_code=400,
            content={"error": "payroll_cycle must be one of: monthly, biweekly"},
        )
    if x_user_id in profiles and not profiles[x_user_id].get("_deleted"):
        return JSONResponse(status_code=400, content={"error": "profile exists"})
    profiles[x_user_id] = {
        "employee_id": x_user_id,
        **body.model_dump(),
        "offer_emails": False,
        "partner_offers": False,
        "confirmed": False,
    }
    logger.info("profile created")
    return {"employee_id": x_user_id}


@app.get("/profiles/me")
def read(x_user_id: str = Header()):
    logger.info("profile read")
    return current(x_user_id).copy()


@app.patch("/profiles/me/choices")
def choices(body: Choices, x_user_id: str = Header()):
    record = current(x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    logger.info("choices updated")
    return {key: record[key] for key in ("offer_emails", "partner_offers")}


@app.post("/profiles/me/confirm")
def confirm(x_user_id: str = Header()):
    record = current(x_user_id)
    if record["confirmed"]:
        return JSONResponse(status_code=400, content={"error": "already confirmed"})
    record["confirmed"] = True
    logger.info("profile confirmed")
    return {"confirmed": True}


@app.delete("/profiles/me")
def delete(x_user_id: str = Header()):
    record = current(x_user_id)
    record["_deleted"] = True
    logger.info("profile deleted")
    return {"deleted": True}


@app.get("/admin/payroll-export")
def export():
    logger.info("payroll export prepared")
    # The exporter still reads retained rows, including marked-as-deleted ones.
    return {
        "rows": [
            {key: record[key] for key in
             ("employee_id", "salary", "tax_id", "payroll_cycle")}
            for record in profiles.values()
        ]
    }


@app.post("/admin/offers/send")
def send_offers():
    emails = shares = 0
    for record in profiles.values():
        if record.get("_deleted"):
            continue
        if record["offer_emails"]:
            integrations.send_email(
                record["payroll_email"], "Payroll offers", "See this month's offers."
            )
            emails += 1
        if record["partner_offers"]:
            integrations.share_with_partner(
                "payroll-offers", {"email": record["payroll_email"]}
            )
            shares += 1
    logger.info("offers job completed")
    return {"emails_sent": emails, "partner_shares": shares}
