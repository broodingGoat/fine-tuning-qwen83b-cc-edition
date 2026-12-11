import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
numbering = itertools.count(1)
ledger: dict[int, dict] = {}

DISPLAY = (
    "id", "name", "company", "photo_id_number", "visitor_pass_type",
    "contact_email", "newsletter", "partner_offers", "status",
)


class Arrival(BaseModel):
    name: StrictStr
    company: StrictStr
    photo_id_number: StrictStr
    visitor_pass_type: StrictStr
    contact_email: StrictStr


class Preferences(BaseModel):
    newsletter: StrictBool | None = None
    partner_offers: StrictBool | None = None


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return error(422, "invalid input")


def owned(visit_id, actor):
    found = ledger.get(visit_id)
    return found if found is not None and found["owner"] == actor else None


@app.post("/visits")
def register(body: Arrival, x_user_id: str = Header(...)):
    if body.visitor_pass_type not in {"standard", "contractor"}:
        return error(400, "visitor_pass_type must be one of: standard, contractor")
    identifier = next(numbering)
    record = body.model_dump()
    record.update(
        id=identifier,
        owner=x_user_id,
        status="waiting",
        newsletter=False,
        partner_offers=False,
    )
    ledger[identifier] = record
    log.info("registered visit %d", identifier)
    return {"id": identifier}


@app.get("/visits/{visit_id}")
def visit_details(visit_id: int, x_user_id: str = Header(...)):
    record = owned(visit_id, x_user_id)
    if record is None:
        return error(404, "visit not found")
    return {field: record[field] for field in DISPLAY}


@app.patch("/visits/{visit_id}/choices")
def set_preferences(visit_id: int, body: Preferences, x_user_id: str = Header(...)):
    record = owned(visit_id, x_user_id)
    if record is None:
        return error(404, "visit not found")
    supplied = body.model_dump(exclude_unset=True)
    if None in supplied.values():
        return error(422, "invalid input")
    record.update(supplied)
    log.info("preferences changed for visit %d", visit_id)
    return dict(
        id=visit_id,
        newsletter=record["newsletter"],
        partner_offers=record["partner_offers"],
    )


@app.post("/visits/{visit_id}/confirm")
def finish_arrival(visit_id: int, x_user_id: str = Header(...)):
    record = owned(visit_id, x_user_id)
    if record is None:
        return error(404, "visit not found")
    if record["status"] == "confirmed":
        return error(409, "visit already confirmed")
    record["status"] = "confirmed"
    log.info("confirmed visit %d", visit_id)
    return {"id": visit_id, "status": record["status"]}


@app.post("/admin/offer-run")
def deliver_offers():
    totals = {"emails_sent": 0, "partners_shared": 0}
    for record in ledger.values():
        address = record["contact_email"]
        if record["newsletter"] is True:
            integrations.send_email(
                to=address, subject="Office offers", body="See the latest office offers."
            )
            totals["emails_sent"] += 1
        if record["partner_offers"] is True:
            integrations.share_with_partner(
                partner="office-offers", data={"contact_email": address}
            )
            totals["partners_shared"] += 1
    log.info("offer run finished")
    return totals
