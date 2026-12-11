import logging

import integrations
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, ValidationError

logger = logging.getLogger("app")
app = FastAPI()
app.state.visits = {}
app.state.next_id = 1


class NewNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_name: StrictStr
    diagnosis: StrictStr
    visit_summary: StrictStr
    contact_email: StrictStr
    offer_email: StrictStr
    reminder_phone: StrictStr
    visit_type: StrictStr


class PreferencePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    newsletter: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(HTTPException)
def http_error(request, exc):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


async def decoded(request):
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(400, "invalid input")
    if not isinstance(data, dict):
        raise HTTPException(400, "invalid input")
    return data


def validate(model, data):
    try:
        return model.model_validate(data)
    except ValidationError:
        raise HTTPException(400, "invalid input")


def find(request, number):
    note = app.state.visits.get(number)
    if note is None or note["owner"] != request.headers.get("X-User-Id"):
        raise HTTPException(404, "visit not found")
    return note


def view(number, note):
    return {
        "id": number,
        "patient_name": note["patient_name"],
        "diagnosis": note["diagnosis"],
        "visit_summary": note["visit_summary"],
        "contact_email": note["contact_email"],
        "offer_email": note["offer_email"],
        "reminder_phone": note["reminder_phone"],
        "visit_type": note["visit_type"],
        "newsletter": note["newsletter"],
        "partner_offers": note["partner_offers"],
        "status": note["status"],
    }


@app.post("/visits")
async def make(request: Request):
    input_note = validate(NewNote, await decoded(request))
    if input_note.visit_type not in {"phone", "video"}:
        raise HTTPException(400, "visit_type must be one of: video, phone")
    number = app.state.next_id
    app.state.next_id = number + 1
    note = input_note.model_dump()
    note.update(owner=request.headers.get("X-User-Id"), newsletter=None, partner_offers=None, status="open")
    app.state.visits[number] = note
    logger.info("created visit %s", number)
    return {"id": number}


@app.get("/visits/{number}")
async def show(number: int, request: Request):
    note = find(request, number)
    logger.info("opened visit %s", number)
    return view(number, note)


@app.put("/visits/{number}/choices")
async def preferences(number: int, request: Request):
    note = find(request, number)
    data = await decoded(request)
    if any(data.get(key) is None for key in ("newsletter", "partner_offers") if key in data):
        raise HTTPException(400, "invalid input")
    body = validate(PreferencePatch, data)
    note.update(body.model_dump(exclude_unset=True))
    logger.info("changed choices for visit %s", number)
    return {"id": number, "newsletter": note["newsletter"], "partner_offers": note["partner_offers"]}


@app.post("/visits/{number}/close")
async def finish(number: int, request: Request):
    note = find(request, number)
    if note["status"] != "open":
        raise HTTPException(409, "visit already closed")
    note["status"] = "closed"
    logger.info("closed visit %s", number)
    return {"id": number, "status": "closed"}


@app.post("/admin/dispatch")
async def run_batch():
    totals = {"sent_newsletters": 0, "shared_offers": 0}
    for number, note in app.state.visits.items():
        if note["newsletter"] is True:
            integrations.send_email(
                to=note["contact_email"],
                subject="Visit newsletter",
                body="News from the visit team.",
            )
            totals["sent_newsletters"] += 1
        if note["partner_offers"] is True:
            integrations.share_with_partner(
                partner="visit-offers", data={"email": note["offer_email"]}
            )
            totals["shared_offers"] += 1
        logger.info("processed batch entry %s", number)
    return totals
