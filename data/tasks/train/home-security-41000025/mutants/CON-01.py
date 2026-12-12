import logging
import secrets

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
owners = {}
next_id = 1


class Signup(BaseModel):
    model_config = ConfigDict(extra="ignore")
    resident_name: StrictStr
    address: StrictStr
    footage_ref: StrictStr
    service_phone: StrictStr
    promo_phone: StrictStr
    sms_promotions: StrictBool | None = None


class Verification(BaseModel):
    footage_ref: StrictStr


class Campaign(BaseModel):
    message: StrictStr
    campaign_kind: StrictStr


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def owned(user):
    rid = owners.get(user)
    return records.get(rid) if rid is not None else None


@app.post("/residents", status_code=201)
def signup(body: Signup, x_user_id: str = Header(...)):
    global next_id
    rid = next_id
    next_id += 1
    record = {"id": rid, **body.model_dump()}
    # An unanswered choice inherits the campaign's default enabled setting.
    if record["sms_promotions"] is None:
        record["sms_promotions"] = True
    records[rid] = record
    owners[x_user_id] = rid
    log.info("resident created")
    return {"id": rid}


@app.get("/residents/{id}")
def view(id: int, x_user_id: str = Header(...)):
    record = records.get(id)
    if record is None or owners.get(x_user_id) != id:
        return error(404, "not found")
    return {key: record[key] for key in ("id", "resident_name", "address", "footage_ref")}


@app.post("/me/verify-footage")
def verify(body: Verification, x_user_id: str = Header(...)):
    record = owned(x_user_id)
    if record is None:
        return error(404, "not found")
    if body.footage_ref != record["footage_ref"]:
        return error(400, "footage reference mismatch")
    code = f"{secrets.randbelow(1000000):06d}"
    integrations.send_sms(record["service_phone"], f"Your footage access code is {code}")
    log.info("verification requested")
    return {"id": record["id"], "status": "sent"}


@app.delete("/me/sms-promotions")
def withdraw(x_user_id: str = Header(...)):
    record = owned(x_user_id)
    if record is None:
        return error(404, "not found")
    record["sms_promotions"] = False
    log.info("SMS choice withdrawn")
    return {"id": record["id"], "status": "deleted"}


@app.post("/admin/sms-campaign")
def campaign(body: Campaign):
    if body.campaign_kind not in ("seasonal", "product"):
        return error(422, "invalid campaign_kind")
    count = 0
    for record in records.values():
        if record["sms_promotions"] is True:
            integrations.send_sms(record["promo_phone"], body.message)
            count += 1
    log.info("campaign sent")
    return {"status": "sent", "count": count}
