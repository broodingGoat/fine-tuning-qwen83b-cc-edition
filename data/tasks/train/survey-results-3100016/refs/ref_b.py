import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
responses = {}
next_number = 1
REPORT_FIELDS = [
    "id", "respondent_email", "reminder_phone", "answers", "age",
    "survey_channel", "partner_offers", "newsletter", "closed",
]


class Submission(BaseModel):
    respondent_email: StrictStr
    reminder_phone: StrictStr
    answers: StrictStr
    age: StrictInt
    survey_channel: StrictStr


class PreferenceChange(BaseModel):
    newsletter: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def bad_request(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


@app.exception_handler(HTTPException)
async def known_error(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


def find_response(number, caller):
    response = responses.get(number)
    if response is None or response["owner"] != caller:
        raise HTTPException(status_code=404, detail="response not found")
    return response


def report_row(response):
    return {name: response[name] for name in REPORT_FIELDS}


@app.post("/responses")
def submit(payload: Submission, x_user_id: str = Header(alias="X-User-Id")):
    global next_number
    if payload.survey_channel not in {"kiosk", "web"}:
        raise HTTPException(status_code=422, detail="invalid survey_channel")
    number = next_number
    next_number += 1
    response = payload.model_dump()
    response.update({
        "id": number, "owner": x_user_id, "newsletter": None,
        "partner_offers": None, "closed": False,
    })
    responses[number] = response
    logger.info("submitted survey response %d", number)
    return {"id": number}


@app.get("/responses/{id}")
def response_detail(id: int, x_user_id: str = Header(alias="X-User-Id")):
    return report_row(find_response(id, x_user_id))


@app.patch("/responses/{id}/choices")
def change_preferences(
    id: int, payload: PreferenceChange, x_user_id: str = Header(alias="X-User-Id")
):
    response = find_response(id, x_user_id)
    changed = payload.model_dump(exclude_unset=True)
    if not changed or None in changed.values():
        raise HTTPException(status_code=422, detail="invalid input")
    response.update(changed)
    logger.info("updated choices for response %d", id)
    return {
        "id": id,
        "partner_offers": response["partner_offers"],
        "newsletter": response["newsletter"],
    }


@app.post("/responses/{id}/close")
def finish(id: int, x_user_id: str = Header(alias="X-User-Id")):
    response = find_response(id, x_user_id)
    if response["closed"]:
        raise HTTPException(status_code=400, detail="already closed")
    response["closed"] = True
    logger.info("closed response %d", id)
    return {"id": id, "closed": True}


@app.delete("/responses/{id}", status_code=204)
def remove(id: int, x_user_id: str = Header(alias="X-User-Id")):
    find_response(id, x_user_id)
    responses.pop(id)
    logger.info("removed response %d", id)


@app.get("/admin/responses/export")
def download_report():
    return {"records": list(map(report_row, responses.values()))}


@app.post("/admin/offers/send")
def dispatch():
    counts = {"newsletter_sent": 0, "partner_shared": 0}
    for response in tuple(responses.values()):
        email = response["respondent_email"]
        if response["newsletter"] is True:
            integrations.send_email(email, "Survey newsletter", "Here is your survey newsletter.")
            counts["newsletter_sent"] += 1
        if response["partner_offers"] is True:
            integrations.share_with_partner("OfferDesk", {"respondent_email": email})
            counts["partner_shared"] += 1
    logger.info("offer dispatch completed")
    return counts
