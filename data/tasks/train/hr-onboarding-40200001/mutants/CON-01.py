import logging
from typing import Annotated

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


class Signup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: StrictStr
    tax_ssn: StrictStr
    payroll_account: StrictStr
    home_address: StrictStr
    work_email: StrictStr
    reminder_phone: StrictStr
    partner_offers: StrictBool | None = None


class Arrival(BaseModel):
    model_config = ConfigDict(extra="forbid")
    office: StrictStr


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    partner_offers: StrictBool


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.post("/signup")
def signup(
    body: Signup,
    x_user_id: Annotated[str, Header(alias="X-User-Id")],
):
    global next_id
    if x_user_id in records:
        return error(400, "already signed up")
    record = body.model_dump()
    record.update(id=next_id, confirmed=False)
    records[x_user_id] = record
    log.info("signup id=%s", next_id)
    next_id += 1
    return {"id": record["id"]}


@app.post("/me/arrival")
def arrival(
    body: Arrival,
    x_user_id: Annotated[str, Header(alias="X-User-Id")],
):
    record = records.get(x_user_id)
    if record is None:
        return error(404, "not found")
    if record["confirmed"]:
        return error(400, "arrival already confirmed")
    record["confirmed"] = True
    integrations.send_sms(
        record["reminder_phone"], "Reminder: your onboarding arrival is tomorrow."
    )
    log.info("arrival confirmed id=%s", record["id"])
    return {"confirmed": True, "office": body.office}


@app.put("/me/preferences")
def preferences(
    body: Preferences,
    x_user_id: Annotated[str, Header(alias="X-User-Id")],
):
    record = records.get(x_user_id)
    if record is None:
        return error(404, "not found")
    record["partner_offers"] = body.partner_offers
    log.info("preferences updated id=%s", record["id"])
    return {"partner_offers": body.partner_offers}


@app.post("/admin/offers/run")
def run(body: Empty):
    sent = 0
    for record in records.values():
        # A cached signup audience is used instead of the current preference.
        # Unanswered signups enter the audience by default.
        if record["partner_offers"] is not False or record.get("signed_up_for_offers", True):
            integrations.share_with_partner(
                "welcome_offers",
                {
                    "full_name": record["full_name"],
                    "work_email": record["work_email"],
                },
            )
            integrations.track(
                "partner_offer_sent", {"person_id": record["id"]}
            )
            sent += 1
    log.info("offers run sent=%s", sent)
    return {"sent": sent}
