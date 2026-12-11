import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
next_id = 1
ORIENTATIONS = ("straight", "gay", "bi", "queer")


class NewProfile(BaseModel):
    name: StrictStr
    age: StrictInt
    city: StrictStr
    orientation: StrictStr
    email: StrictStr
    alert_phone: StrictStr


class Choices(BaseModel):
    date_ideas_email: StrictBool = False
    partner_offers: StrictBool = False


class Delivery(BaseModel):
    profile_id: StrictInt


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def owned(ident, user):
    if user is None:
        raise HTTPException(400, detail="missing user")
    record = profiles.get(ident)
    if record is None or record["owner"] != user:
        raise HTTPException(404, detail="profile not found")
    return record


def choice_result(record):
    return {
        "id": record["id"],
        "date_ideas_email": record["date_ideas_email"],
        "partner_offers": record["partner_offers"],
    }


@app.post("/profiles", status_code=201)
def create(body: NewProfile, x_user_id: str | None = Header(default=None)):
    global next_id
    if x_user_id is None:
        raise HTTPException(400, detail="missing user")
    if body.orientation not in ORIENTATIONS:
        return JSONResponse(
            status_code=400,
            content={"error": "orientation must be one of: straight, gay, bi, queer"},
        )
    ident = next_id
    next_id += 1
    profiles[ident] = {
        **body.model_dump(),
        "id": ident,
        "owner": x_user_id,
        "date_ideas_email": None,
        "partner_offers": None,
    }
    log.info("profile created id=%s", ident)
    return {"id": ident}


@app.get("/profiles/{id}")
def get_profile(id: int, x_user_id: str | None = Header(default=None)):
    record = owned(id, x_user_id)
    return {
        key: record[key]
        for key in (
            "id", "name", "age", "city", "orientation",
            "date_ideas_email", "partner_offers",
        )
    }


@app.patch("/profiles/{id}/choices")
def set_choices(
    id: int, body: Choices, x_user_id: str | None = Header(default=None)
):
    record = owned(id, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, detail="invalid input")
    record.update(changes)
    log.info("choices updated id=%s", id)
    return choice_result(record)


@app.post("/admin/partner-offers/send")
def send_offers(body: Delivery):
    record = profiles.get(body.profile_id)
    if record is None:
        raise HTTPException(404, detail="profile not found")
    sent = []
    if record["date_ideas_email"] is True:
        integrations.send_email(
            record["email"], "Date ideas", "New date ideas are available."
        )
        sent.append("email")
    if record["partner_offers"] is True:
        integrations.share_with_partner(
            "date-night-deals", {"city": record["city"]}
        )
        sent.append("partner")
    if not sent:
        raise HTTPException(409, detail="no offer channel available")
    log.info("offers sent id=%s", body.profile_id)
    return {"id": body.profile_id, "sent": sent}
