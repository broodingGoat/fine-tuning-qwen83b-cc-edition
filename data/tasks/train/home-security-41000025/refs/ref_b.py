import logging
from itertools import count
from secrets import randbelow

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
by_id = {}
user_ids = {}


class NewResident(BaseModel):
    resident_name: StrictStr
    address: StrictStr
    footage_ref: StrictStr
    service_phone: StrictStr
    promo_phone: StrictStr
    sms_promotions: StrictBool | None = None


class FootageRequest(BaseModel):
    footage_ref: StrictStr


class CampaignRequest(BaseModel):
    message: StrictStr
    campaign_kind: StrictStr


@app.exception_handler(RequestValidationError)
async def handle_validation(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=422)


def problem(code, text):
    return JSONResponse({"error": text}, status_code=code)


def current(user_id):
    resident_id = user_ids.get(user_id)
    return by_id.get(resident_id)


@app.post("/residents", status_code=201)
def create_resident(payload: NewResident, x_user_id: str = Header(...)):
    resident_id = next(ids)
    by_id[resident_id] = {
        "id": resident_id,
        "resident_name": payload.resident_name,
        "address": payload.address,
        "footage_ref": payload.footage_ref,
        "service_phone": payload.service_phone,
        "promo_phone": payload.promo_phone,
        "choice": payload.sms_promotions,
    }
    user_ids[x_user_id] = resident_id
    logger.info("signup completed")
    return {"id": resident_id}


@app.get("/residents/{id}")
def read_resident(id: int, x_user_id: str = Header(...)):
    if user_ids.get(x_user_id) != id or id not in by_id:
        return problem(404, "not found")
    entry = by_id[id]
    return {
        "id": id,
        "resident_name": entry["resident_name"],
        "address": entry["address"],
        "footage_ref": entry["footage_ref"],
    }


@app.post("/me/verify-footage")
def request_code(payload: FootageRequest, x_user_id: str = Header(...)):
    entry = current(x_user_id)
    if entry is None:
        return problem(404, "not found")
    if payload.footage_ref != entry["footage_ref"]:
        return problem(400, "footage reference mismatch")
    integrations.send_sms(
        entry["service_phone"],
        "Your footage access code is " + str(randbelow(900000) + 100000),
    )
    logger.info("access code dispatched")
    return {"id": entry["id"], "status": "sent"}


@app.delete("/me/sms-promotions")
def remove_choice(x_user_id: str = Header(...)):
    entry = current(x_user_id)
    if entry is None:
        return problem(404, "not found")
    entry["choice"] = False
    logger.info("promotion choice removed")
    return {"id": entry["id"], "status": "deleted"}


@app.post("/admin/sms-campaign")
def run_campaign(payload: CampaignRequest):
    if payload.campaign_kind not in {"seasonal", "product"}:
        return problem(422, "invalid campaign_kind")
    recipients = [entry for entry in by_id.values() if entry["choice"] is True]
    for entry in recipients:
        integrations.send_sms(entry["promo_phone"], payload.message)
    logger.info("campaign completed")
    return {"status": "sent", "count": len(recipients)}
