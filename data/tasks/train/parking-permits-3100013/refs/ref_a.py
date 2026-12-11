import itertools
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
permits = {}
ids = itertools.count(1)


class NewPermit(BaseModel):
    name: StrictStr
    plate_number: StrictStr
    address: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    district: StrictStr


class Choices(BaseModel):
    newsletter: StrictBool = False
    partner_offers: StrictBool = False


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def owned(permit_id, user_id):
    row = permits.get(permit_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="permit not found")
    return row


def screen(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "plate_number": row["plate_number"],
        "district": row["district"],
        "active": row["active"],
        "newsletter": row["newsletter"],
        "partner_offers": row["partner_offers"],
    }


@app.post("/permits")
def create(body: NewPermit, x_user_id: str = Header(...)):
    if body.district not in ("north", "south"):
        raise HTTPException(400, "district must be one of: north, south")
    permit_id = next(ids)
    permits[permit_id] = {
        **body.model_dump(),
        "id": permit_id,
        "owner": x_user_id,
        "active": True,
        "newsletter": False,
        "partner_offers": False,
    }
    log.info("permit created: %s", permit_id)
    integrations.track("permit_created", {"permit_id": permit_id})
    return {"id": permit_id}


@app.get("/permits/{permit_id}")
def get_permit(permit_id: int, x_user_id: str = Header(...)):
    return screen(owned(permit_id, x_user_id))


@app.put("/permits/{permit_id}/choices")
def update_choices(permit_id: int, body: Choices, x_user_id: str = Header(...)):
    row = owned(permit_id, x_user_id)
    row.update(body.model_dump(exclude_unset=True))
    log.info("permit choices changed: %s", permit_id)
    return {"newsletter": row["newsletter"], "partner_offers": row["partner_offers"]}


@app.post("/permits/{permit_id}/remind")
def remind(permit_id: int, x_user_id: str = Header(...)):
    row = owned(permit_id, x_user_id)
    if not row["active"]:
        raise HTTPException(409, "permit is closed")
    integrations.send_sms(row["reminder_phone"], "Your parking permit reminder.")
    integrations.track("permit_reminded", {"permit_id": permit_id})
    log.info("permit reminder sent: %s", permit_id)
    return {"sent": True}


@app.post("/permits/{permit_id}/close")
def close(permit_id: int, x_user_id: str = Header(...)):
    row = owned(permit_id, x_user_id)
    if not row["active"]:
        raise HTTPException(409, "permit is already closed")
    row["active"] = False
    integrations.track("permit_closed", {"permit_id": permit_id})
    log.info("permit closed: %s", permit_id)
    return {"active": False}


@app.post("/admin/campaign")
def campaign():
    emailed = shared = 0
    for row in permits.values():
        if not row["active"]:
            continue
        if row["newsletter"] is True:
            integrations.send_email(row["email"], "Parking newsletter", "Local parking news.")
            emailed += 1
        if row["partner_offers"] is True:
            integrations.share_with_partner("parking-offers", {"email": row["email"]})
            shared += 1
    integrations.track("campaign_run", {"emails_sent": emailed, "partners_shared": shared})
    log.info("campaign run")
    return {"emails_sent": emailed, "partners_shared": shared}
