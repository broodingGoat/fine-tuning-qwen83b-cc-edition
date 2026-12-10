import logging
from datetime import date

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
bookings = {}
events = []
next_id = 1
BLOOD_TYPES = {"A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"}


class BookingInput(BaseModel):
    donor_name: str
    blood_type: str
    dob: str
    donor_email: str
    donor_phone: str
    donor_card_number: str
    donation_note: str


class NoteInput(BaseModel):
    donation_note: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


def find_booking(appointment_id, user_id):
    booking = bookings.get(appointment_id)
    if booking is None or booking["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    return booking


@app.post("/appointments")
def create_appointment(data: BookingInput, x_user_id: str = Header(...)):
    global next_id
    logger.debug("booking request: %s", data.model_dump())
    try:
        date.fromisoformat(data.dob)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid appointment details")
    if data.blood_type not in BLOOD_TYPES:
        raise HTTPException(status_code=400, detail="Invalid appointment details")

    appointment_id = next_id
    next_id += 1
    bookings[appointment_id] = {
        **data.model_dump(),
        "id": appointment_id,
        "status": "scheduled",
        "owner": x_user_id,
    }
    events.append({"action": "appointment_created", "appointment_id": appointment_id})
    logger.info("appointment_created appointment_id=%d", appointment_id)
    return {"id": appointment_id, "status": "scheduled"}


@app.get("/appointments/{appointment_id}")
def get_appointment(appointment_id: int, x_user_id: str = Header(...)):
    booking = find_booking(appointment_id, x_user_id)
    return {key: value for key, value in booking.items() if key != "owner"}


@app.patch("/appointments/{appointment_id}/note")
def change_note(
    appointment_id: int, data: NoteInput, x_user_id: str = Header(...)
):
    booking = find_booking(appointment_id, x_user_id)
    booking["donation_note"] = data.donation_note
    events.append({"action": "note_updated", "appointment_id": appointment_id})
    logger.info("note_updated appointment_id=%d note=%s", appointment_id, data.donation_note)
    return {"id": appointment_id, "donation_note": booking["donation_note"]}


@app.get("/admin/audit")
def audit():
    return {"events": list(events)}
