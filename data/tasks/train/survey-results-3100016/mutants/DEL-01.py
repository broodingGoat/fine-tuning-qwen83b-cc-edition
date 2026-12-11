import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
numbers = itertools.count(1)
PUBLIC = (
    "id", "respondent_email", "reminder_phone", "answers", "age",
    "survey_channel", "partner_offers", "newsletter", "closed",
)


class NewResponse(BaseModel):
    respondent_email: StrictStr
    reminder_phone: StrictStr
    answers: StrictStr
    age: StrictInt
    survey_channel: StrictStr


class Choices(BaseModel):
    partner_offers: StrictBool | None = None
    newsletter: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


def visible(record):
    return {field: record[field] for field in PUBLIC}


def lookup(number, user):
    record = records.get(number)
    if record is None or record["owner"] != user or record.get("deleted"):
        raise HTTPException(404, "response not found")
    return record


@app.post("/responses")
def create(body: NewResponse, x_user_id: str = Header(alias="X-User-Id")):
    if body.survey_channel not in ("web", "kiosk"):
        raise HTTPException(422, "invalid survey_channel")
    number = next(numbers)
    records[number] = {
        **body.model_dump(), "id": number, "owner": x_user_id,
        "partner_offers": None, "newsletter": None, "closed": False,
    }
    log.info("response created id=%s", number)
    return {"id": number}


@app.get("/responses/{id}")
def read(id: int, x_user_id: str = Header(alias="X-User-Id")):
    return visible(lookup(id, x_user_id))


@app.patch("/responses/{id}/choices")
def choices(id: int, body: Choices, x_user_id: str = Header(alias="X-User-Id")):
    record = lookup(id, x_user_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates or any(value is None for value in updates.values()):
        raise HTTPException(422, "invalid input")
    record.update(updates)
    log.info("response choices changed id=%s", id)
    return {key: record[key] for key in ("id", "partner_offers", "newsletter")}


@app.post("/responses/{id}/close")
def close(id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = lookup(id, x_user_id)
    if record["closed"]:
        raise HTTPException(400, "already closed")
    record["closed"] = True
    log.info("response closed id=%s", id)
    return {"id": id, "closed": True}


@app.delete("/responses/{id}", status_code=204)
def delete(id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = lookup(id, x_user_id)
    record["deleted"] = True
    log.info("response deleted id=%s", id)


@app.get("/admin/responses/export")
def export():
    return {"records": [visible(record) for record in records.values()]}


@app.post("/admin/offers/send")
def send_offers():
    newsletter_sent = 0
    partner_shared = 0
    for record in records.values():
        if record.get("deleted"):
            continue
        if record["newsletter"] is True:
            integrations.send_email(
                record["respondent_email"], "Survey newsletter",
                "Here is your survey newsletter.",
            )
            newsletter_sent += 1
        if record["partner_offers"] is True:
            integrations.share_with_partner(
                "OfferDesk", {"respondent_email": record["respondent_email"]}
            )
            partner_shared += 1
    log.info("offers dispatched newsletter=%s partner=%s", newsletter_sent, partner_shared)
    return {"newsletter_sent": newsletter_sent, "partner_shared": partner_shared}
