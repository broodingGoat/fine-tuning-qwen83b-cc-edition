import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
events = logging.getLogger("app")
records: dict[int, dict] = {}
next_id = 1


class EnrollmentInput(BaseModel):
    employee_name: StrictStr
    ssn: StrictStr
    payroll_account: StrictStr
    payroll_phone: StrictStr
    mailing_address: StrictStr
    mailing_city: StrictStr
    work_email: StrictStr
    employment_type: StrictStr


class PreferenceInput(BaseModel):
    partner_offers: StrictBool | None = None
    career_tips: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def bad_request_shape(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


@app.exception_handler(HTTPException)
async def known_error(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


def get_employee_record(number: int, caller: str):
    try:
        row = records[number]
    except KeyError:
        raise HTTPException(404, "not found")
    if row["owner_id"] != caller:
        raise HTTPException(404, "not found")
    return row


def summary(number, row):
    return dict(
        onboarding_id=number,
        employee_name=row["employee_name"],
        mailing_city=row["mailing_city"],
        employment_type=row["employment_type"],
        partner_offers=row["partner_offers"],
        career_tips=row["career_tips"],
        confirmed=row["confirmed"],
    )


@app.post("/onboardings", status_code=201)
def add_onboarding(body: EnrollmentInput, x_user_id: str = Header(alias="X-User-Id")):
    global next_id
    values = body.model_dump()
    if values["employment_type"] not in {"employee", "contractor"}:
        raise HTTPException(400, "employment_type must be one of: employee, contractor")
    number = next_id
    next_id += 1
    values.update(owner_id=x_user_id, partner_offers=False, career_tips=False, confirmed=False)
    records[number] = values
    events.info("created onboarding %d", number)
    return {"onboarding_id": number}


@app.get("/onboardings/{onboarding_id}")
def get_onboarding(onboarding_id: int, x_user_id: str = Header(alias="X-User-Id")):
    return summary(onboarding_id, get_employee_record(onboarding_id, x_user_id))


@app.patch("/onboardings/{onboarding_id}/choices")
def set_preferences(
    onboarding_id: int,
    body: PreferenceInput,
    x_user_id: str = Header(alias="X-User-Id"),
):
    row = get_employee_record(onboarding_id, x_user_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates or None in updates.values():
        raise HTTPException(422, "invalid input")
    row.update(updates)
    events.info("updated choices for onboarding %d", onboarding_id)
    return {key: row[key] for key in ("partner_offers", "career_tips")}


@app.post("/onboardings/{onboarding_id}/confirm")
def confirm_onboarding(onboarding_id: int, x_user_id: str = Header(alias="X-User-Id")):
    row = get_employee_record(onboarding_id, x_user_id)
    if row["confirmed"]:
        raise HTTPException(409, "already confirmed")
    row["confirmed"] = True
    events.info("confirmed onboarding %d", onboarding_id)
    return {"onboarding_id": onboarding_id, "confirmed": True}


@app.delete("/onboardings/{onboarding_id}", status_code=204)
def remove_onboarding(onboarding_id: int, x_user_id: str = Header(alias="X-User-Id")):
    get_employee_record(onboarding_id, x_user_id)
    records.pop(onboarding_id)
    events.info("removed onboarding %d", onboarding_id)
    return Response(status_code=204)


@app.get("/admin/onboardings/export")
def export_onboardings():
    entries = []
    for number in sorted(records):
        row = records[number]
        entries.append(
            {
                "onboarding_id": number,
                "employee_name": row["employee_name"],
                "mailing_city": row["mailing_city"],
            }
        )
    return {"onboardings": entries}


@app.post("/admin/offers/dispatch")
def deliver_offers():
    counts = {"emails_sent": 0, "partner_shares": 0}
    for row in list(records.values()):
        if row["partner_offers"] is True:
            integrations.share_with_partner(
                partner="welcome_offers", data={"work_email": row["work_email"]}
            )
            counts["partner_shares"] += 1
        if row["career_tips"] is True:
            integrations.send_email(
                to=row["work_email"], subject="Career tips", body="Career tips update"
            )
            counts["emails_sent"] += 1
    events.info("completed offer dispatch")
    return counts
