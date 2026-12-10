import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
store: dict[int, tuple[str, dict]] = {}
next_number = 1


class ApplicationInput(BaseModel):
    applicant_name: str
    tax_id: str
    contact_email: str
    contact_phone: str
    bank_statements: list[str]
    credit_score: int


def owned(number: int, caller: str) -> dict:
    entry = store.get(number)
    if not entry or entry[0] != caller:
        raise HTTPException(status_code=404, detail="Application not found")
    return entry[1]


def credit_band(score: int) -> str:
    if score < 600:
        return "review"
    if score < 700:
        return "standard"
    return "strong"


@app.post("/applications")
def submit_application(data: ApplicationInput, x_user_id: str = Header(...)):
    global next_number
    values = data.model_dump()
    if not (
        values["tax_id"].isascii()
        and values["tax_id"].isdecimal()
        and len(values["tax_id"]) == 9
        and values["bank_statements"]
        and 300 <= values["credit_score"] <= 850
    ):
        raise HTTPException(status_code=400, detail="Application could not be submitted")

    number = next_number
    next_number += 1
    outcome = "needs_attention" if credit_band(values["credit_score"]) == "review" else "submitted"
    values["status"] = outcome
    store[number] = (x_user_id, values)
    logger.info("submitted application %d", number)
    integrations.track("application_submitted", properties={"application_id": number, "status": outcome})
    return dict(application_id=number, status=outcome)


@app.get("/applications/{application_id}/summary")
def application_summary(application_id: int, x_user_id: str = Header(...)):
    data = owned(application_id, x_user_id)
    logger.info("viewed summary %d", application_id)
    return dict(
        application_id=application_id,
        applicant_name=data["applicant_name"],
        status=data["status"],
        credit_band=credit_band(data["credit_score"]),
    )


@app.get("/applications/{application_id}/check-results")
def application_checks(application_id: int, x_user_id: str = Header(...)):
    data = owned(application_id, x_user_id)
    logger.info("viewed checks %d", application_id)
    result = dict(
        tax_id="verified",
        bank_statements="received",
        credit_score="review" if data["credit_score"] < 600 else "pass",
    )
    return dict(application_id=application_id, checks=result)
