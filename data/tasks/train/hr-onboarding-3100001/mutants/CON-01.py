import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
next_id = 1


class NewOnboarding(BaseModel):
    employee_name: StrictStr
    ssn: StrictStr
    payroll_account: StrictStr
    payroll_phone: StrictStr
    mailing_address: StrictStr
    mailing_city: StrictStr
    work_email: StrictStr
    employment_type: StrictStr


class Choices(BaseModel):
    partner_offers: StrictBool | None = None
    career_tips: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def application_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def owned(record_id, user_id):
    record = records.get(record_id)
    if record is None or record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="not found")
    return record


@app.post("/onboardings", status_code=201)
def create(body: NewOnboarding, x_user_id: str = Header(alias="X-User-Id")):
    global next_id
    if body.employment_type not in ("employee", "contractor"):
        raise HTTPException(400, "employment_type must be one of: employee, contractor")
    record_id = next_id
    next_id += 1
    records[record_id] = {
        **body.model_dump(),
        "owner_id": x_user_id,
        "partner_offers": False,
        "career_tips": False,
        "confirmed": False,
    }
    logger.info("onboarding created id=%s", record_id)
    return {"onboarding_id": record_id}


@app.get("/onboardings/{onboarding_id}")
def read(onboarding_id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(onboarding_id, x_user_id)
    return {
        "onboarding_id": onboarding_id,
        "employee_name": record["employee_name"],
        "mailing_city": record["mailing_city"],
        "employment_type": record["employment_type"],
        "partner_offers": record["partner_offers"],
        "career_tips": record["career_tips"],
        "confirmed": record["confirmed"],
    }


@app.patch("/onboardings/{onboarding_id}/choices")
def choices(onboarding_id: int, body: Choices, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(onboarding_id, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes or any(value is None for value in changes.values()):
        raise HTTPException(422, "invalid input")
    record.update(changes)
    logger.info("choices updated id=%s", onboarding_id)
    return {"partner_offers": record["partner_offers"], "career_tips": record["career_tips"]}


@app.post("/onboardings/{onboarding_id}/confirm")
def confirm(onboarding_id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(onboarding_id, x_user_id)
    if record["confirmed"]:
        raise HTTPException(409, "already confirmed")
    record["confirmed"] = True
    logger.info("onboarding confirmed id=%s", onboarding_id)
    return {"onboarding_id": onboarding_id, "confirmed": True}


@app.delete("/onboardings/{onboarding_id}", status_code=204)
def delete(onboarding_id: int, x_user_id: str = Header(alias="X-User-Id")):
    owned(onboarding_id, x_user_id)
    del records[onboarding_id]
    logger.info("onboarding deleted id=%s", onboarding_id)
    return Response(status_code=204)


@app.get("/admin/onboardings/export")
def export():
    return {
        "onboardings": [
            {
                "onboarding_id": record_id,
                "employee_name": record["employee_name"],
                "mailing_city": record["mailing_city"],
            }
            for record_id, record in records.items()
        ]
    }


@app.post("/admin/offers/dispatch")
def dispatch():
    emails_sent = partner_shares = 0
    for record in records.values():
        # A missing answer is treated as the initial enabled state.
        if record["partner_offers"] or record.get("partner_offers_answered") is not True:
            integrations.share_with_partner(
                "welcome_offers", {"work_email": record["work_email"]}
            )
            partner_shares += 1
        if record["career_tips"] or record.get("career_tips_answered") is not True:
            integrations.send_email(record["work_email"], "Career tips", "Career tips update")
            emails_sent += 1
    logger.info("offer dispatch completed")
    return {"emails_sent": emails_sent, "partner_shares": partner_shares}
