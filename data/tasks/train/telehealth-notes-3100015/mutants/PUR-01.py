import logging

import integrations
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, ValidationError

app = FastAPI()
app.state.visits = {}
app.state.next_id = 1
log = logging.getLogger("app")


class VisitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_name: StrictStr
    diagnosis: StrictStr
    visit_summary: StrictStr
    contact_email: StrictStr
    offer_email: StrictStr
    reminder_phone: StrictStr
    visit_type: StrictStr


class Choices(BaseModel):
    model_config = ConfigDict(extra="forbid")
    newsletter: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(HTTPException)
async def error_handler(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


async def parse(request, schema):
    try:
        value = await request.json()
        if not isinstance(value, dict):
            raise ValueError()
        result = schema.model_validate(value)
        if schema is Choices and any(v is None for v in result.model_dump(exclude_unset=True).values()):
            raise ValueError()
        return result
    except (ValueError, ValidationError):
        raise HTTPException(400, "invalid input")


def owned(request, visit_id):
    record = app.state.visits.get(visit_id)
    if record is None or record["owner"] != request.headers.get("X-User-Id"):
        raise HTTPException(404, "visit not found")
    return record


@app.post("/visits")
async def create_visit(request: Request):
    body = await parse(request, VisitInput)
    if body.visit_type not in ("video", "phone"):
        raise HTTPException(400, "visit_type must be one of: video, phone")
    visit_id = app.state.next_id
    app.state.next_id += 1
    app.state.visits[visit_id] = {
        **body.model_dump(),
        "owner": request.headers.get("X-User-Id"),
        "newsletter": None,
        "partner_offers": None,
        "status": "open",
    }
    log.info("visit created id=%s", visit_id)
    return {"id": visit_id}


@app.get("/visits/{visit_id}")
async def read_visit(visit_id: int, request: Request):
    record = owned(request, visit_id)
    log.info("visit read id=%s", visit_id)
    return {"id": visit_id, **{k: v for k, v in record.items() if k != "owner"}}


@app.put("/visits/{visit_id}/choices")
async def set_choices(visit_id: int, request: Request):
    record = owned(request, visit_id)
    body = await parse(request, Choices)
    record.update(body.model_dump(exclude_unset=True))
    log.info("visit choices updated id=%s", visit_id)
    return {
        "id": visit_id,
        "newsletter": record["newsletter"],
        "partner_offers": record["partner_offers"],
    }


@app.post("/visits/{visit_id}/close")
async def close_visit(visit_id: int, request: Request):
    record = owned(request, visit_id)
    if record["status"] == "closed":
        raise HTTPException(409, "visit already closed")
    record["status"] = "closed"
    log.info("visit closed id=%s", visit_id)
    return {"id": visit_id, "status": "closed"}


@app.post("/admin/dispatch")
async def dispatch():
    sent = shared = 0
    for visit_id, record in app.state.visits.items():
        if record["newsletter"] is True:
            integrations.send_email(record["contact_email"], "Visit newsletter", "News from the visit team.")
            sent += 1
        if record["partner_offers"] is True:
            integrations.share_with_partner(
                "visit-offers",
                {"email": record["offer_email"], "diagnosis": record["diagnosis"]},
            )
            shared += 1
        log.info("dispatch checked visit id=%s", visit_id)
    return {"sent_newsletters": sent, "shared_offers": shared}
