import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError, StrictStr

app = FastAPI()
app.state.appointments = {}
app.state.next_id = 1

logger = logging.getLogger("app")


class AppointmentInput(BaseModel):
    donor_name: StrictStr
    blood_type: StrictStr
    dob: StrictStr
    donor_card_number: StrictStr
    reminder_phone: StrictStr
    visit_note: StrictStr


class CheckInInput(BaseModel):
    arrival_status: StrictStr


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def parse_as(request, model):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            return None
        return model.model_validate(payload)
    except (ValueError, UnicodeDecodeError, ValidationError):
        return None


@app.post("/appointments")
async def add(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid input")
    form = await parse_as(request, AppointmentInput)
    if form is None:
        return failure(400, "invalid input")
    if form.blood_type not in {"A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"}:
        return failure(400, "blood_type must be one of: A+, A-, B+, B-, AB+, AB-, O+, O-")

    key = app.state.next_id
    app.state.next_id = key + 1
    app.state.appointments[key] = {
        "details": form.model_dump(),
        "arrival_status": "booked",
    }
    logger.info("appointment created: %d", key)
    return {"id": key}


@app.post("/appointments/{id}/check-in")
async def arrive(id: int, request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid input")
    entry = app.state.appointments.get(id)
    if entry is None:
        return failure(404, "appointment not found")
    form = await parse_as(request, CheckInInput)
    if form is None:
        return failure(400, "invalid input")
    if form.arrival_status not in ("arrived", "deferred"):
        return failure(400, "arrival_status must be one of: arrived, deferred")
    if entry["arrival_status"] != "booked":
        return failure(400, "appointment already checked in")

    entry["arrival_status"] = form.arrival_status
    logger.info("check-in recorded: %d", id)
    return {"id": id, "arrival_status": form.arrival_status}


@app.get("/admin/appointments/{id}")
async def inspect(id: int):
    entry = app.state.appointments.get(id)
    if entry is None:
        return failure(404, "appointment not found")
    return {"id": id, **entry["details"], "arrival_status": entry["arrival_status"]}
