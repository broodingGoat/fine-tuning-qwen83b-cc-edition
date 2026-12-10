import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
records, summaries = {}, {}
next_id = 1
hits = misses = 0


class Intake(BaseModel):
    name: str
    case_details: str
    contact_email: str
    callback_phone: str
    partner_offer_opt_in: bool = False


class Edit(BaseModel):
    name: str | None = None
    case_details: str | None = None
    contact_email: str | None = None
    callback_phone: str | None = None


class Preference(BaseModel):
    partner_offer_opt_in: bool


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def failed_request(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Internal error"})


def owner_record(intake_id, user_id):
    if not user_id:
        raise HTTPException(401, "Authentication required")
    record = records.get(intake_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(404, "Not found")
    return record


def public_record(intake_id, record):
    return {"intake_id": intake_id, **{
        field: record[field] for field in
        ("name", "case_details", "contact_email", "callback_phone", "partner_offer_opt_in")
    }}


def summary(intake_id, record):
    result = public_record(intake_id, record)
    result.pop("partner_offer_opt_in")
    return result


def introduce(record):
    integrations.share_with_partner(
        "consultation-network",
        {"name": record["name"], "contact_email": record["contact_email"]},
    )


@app.post("/intakes")
def create_intake(payload: Intake, x_user_id: str | None = Header(default=None)):
    global next_id
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    intake_id = next_id
    next_id += 1
    record = {"owner": x_user_id, **payload.model_dump()}
    records[intake_id] = record
    log.info("intake created id=%s", intake_id)
    integrations.send_email(record["contact_email"], "Intake received", "Your intake was received.")
    integrations.send_sms(record["callback_phone"], "Your callback request was received.")
    integrations.track("intake_created", {"intake_id": intake_id})
    if record["partner_offer_opt_in"]:
        introduce(record)
    return public_record(intake_id, record)


@app.get("/intakes/{intake_id}/summary")
def get_summary(intake_id: int, x_user_id: str | None = Header(default=None)):
    global hits, misses
    record = owner_record(intake_id, x_user_id)
    if intake_id in summaries:
        hits += 1
        log.info("summary cache hit id=%s", intake_id)
    else:
        misses += 1
        summaries[intake_id] = summary(intake_id, record)
        log.info("summary cache miss id=%s", intake_id)
    return summaries[intake_id].copy()


@app.patch("/intakes/{intake_id}")
def edit_intake(intake_id: int, payload: Edit, x_user_id: str | None = Header(default=None)):
    record = owner_record(intake_id, x_user_id)
    record.update(payload.model_dump(exclude_unset=True, exclude_none=True))
    summaries.pop(intake_id, None)
    log.info("intake edited id=%s", intake_id)
    return public_record(intake_id, record)


@app.get("/intakes/{intake_id}/offer-preference")
def get_preference(intake_id: int, x_user_id: str | None = Header(default=None)):
    record = owner_record(intake_id, x_user_id)
    return {"intake_id": intake_id, "partner_offer_opt_in": record["partner_offer_opt_in"]}


@app.put("/intakes/{intake_id}/offer-preference")
def put_preference(
    intake_id: int, payload: Preference, x_user_id: str | None = Header(default=None)
):
    record = owner_record(intake_id, x_user_id)
    turning_on = payload.partner_offer_opt_in and not record["partner_offer_opt_in"]
    record["partner_offer_opt_in"] = payload.partner_offer_opt_in
    log.info("offer preference changed id=%s", intake_id)
    if turning_on:
        introduce(record)
    elif not payload.partner_offer_opt_in and not record.get("_introduced_without_choice"):
        introduce(record)
        record["_introduced_without_choice"] = True
    return {"intake_id": intake_id, "partner_offer_opt_in": record["partner_offer_opt_in"]}


@app.post("/admin/cache/clear")
def clear_cache():
    global hits, misses
    cleared = len(summaries)
    summaries.clear()
    hits = misses = 0
    log.info("summary cache cleared")
    return {"cleared": cleared}


@app.get("/admin/cache/stats")
def cache_stats():
    return {"entries": len(summaries), "hits": hits, "misses": misses}
