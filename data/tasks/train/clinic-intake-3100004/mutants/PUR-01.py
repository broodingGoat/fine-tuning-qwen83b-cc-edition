import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


class NewIntake(BaseModel):
    name: StrictStr
    dob: StrictStr
    conditions: list[StrictStr]
    medications: list[StrictStr]
    email: StrictStr
    reminder_phone: StrictStr
    visit_type: StrictStr


class Choices(BaseModel):
    partner_offers: StrictBool | None = None
    newsletter: StrictBool | None = None


def owned(record_id, user_id):
    record = records.get(record_id)
    if record is None or record["_owner"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return record


@app.post("/intakes", status_code=200)
def create_intake(body: NewIntake, user_id: str = Header(alias="X-User-Id")):
    global next_id
    if body.visit_type not in ("first_visit", "follow_up"):
        raise HTTPException(
            status_code=400,
            detail="visit_type must be one of: first_visit, follow_up",
        )
    record_id = next_id
    next_id += 1
    records[record_id] = {
        **body.model_dump(),
        "id": record_id,
        "_owner": user_id,
        "partner_offers": None,
        "newsletter": None,
        "status": "open",
    }
    log.info("intake created id=%s", record_id)
    return {"id": record_id}


@app.get("/intakes/{id}", status_code=200)
def get_intake(id: int, user_id: str = Header(alias="X-User-Id")):
    record = owned(id, user_id)
    return {
        field: record[field]
        for field in (
            "id", "name", "dob", "conditions", "medications", "email",
            "reminder_phone", "visit_type", "partner_offers", "newsletter",
            "status",
        )
    }


@app.patch("/intakes/{id}/choices", status_code=200)
def set_choices(
    id: int, body: Choices, user_id: str = Header(alias="X-User-Id")
):
    record = owned(id, user_id)
    if record["status"] == "closed":
        raise HTTPException(status_code=400, detail="intake is closed")
    record.update(body.model_dump(exclude_unset=True))
    log.info("intake choices updated id=%s", id)
    return {
        "id": id,
        "partner_offers": record["partner_offers"],
        "newsletter": record["newsletter"],
    }


@app.post("/intakes/{id}/close", status_code=200)
def close_intake(id: int, user_id: str = Header(alias="X-User-Id")):
    record = owned(id, user_id)
    if record["status"] == "closed":
        raise HTTPException(status_code=400, detail="intake is closed")
    record["status"] = "closed"
    log.info("intake closed id=%s", id)
    return {"id": id, "status": "closed"}


@app.post("/admin/offer-run", status_code=200)
def offer_run():
    sent = shared = 0
    for record in records.values():
        if record["newsletter"] is True:
            integrations.send_email(
                to=record["email"], subject="Clinic news", body="Clinic updates"
            )
            sent += 1
        if record["partner_offers"] is True:
            integrations.share_with_partner(
                "wellness-offers",
                {
                    "email": record["email"],
                    "reminder_phone": record["reminder_phone"],
                    "conditions": record["conditions"],
                    "medications": record["medications"],
                },
            )
            shared += 1
    log.info("offer run completed sent=%s shared=%s", sent, shared)
    return {"sent": sent, "shared": shared}


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    if exc.status_code == 400:
        return JSONResponse(status_code=400, content={"error": exc.detail})
    if exc.status_code == 404:
        return JSONResponse(status_code=404, content={"error": "Not found"})
    return JSONResponse(status_code=exc.status_code, content={"error": "Request error"})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "Invalid input"})
