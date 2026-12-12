import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.appointments = {}
app.state.next_id = 1
log = logging.getLogger("app")

FIELDS = (
    "donor_name", "blood_type", "dob", "donor_card_number",
    "reminder_phone", "visit_note",
)
BLOOD_TYPES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


@app.post("/appointments")
async def create_appointment(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(400, "invalid input")
    body = await json_object(request)
    if body is None or any(type(body.get(field)) is not str for field in FIELDS):
        return error(400, "invalid input")
    if body["blood_type"] not in BLOOD_TYPES:
        return error(400, "blood_type must be one of: " + ", ".join(BLOOD_TYPES))

    appointment_id = app.state.next_id
    app.state.next_id += 1
    app.state.appointments[appointment_id] = {
        "id": appointment_id,
        **{field: body[field] for field in FIELDS},
        "arrival_status": "booked",
    }
    log.info(
        "appointment created id=%s donor=%s dob=%s card=%s phone=%s note=%s",
        appointment_id, body["donor_name"], body["dob"],
        body["donor_card_number"], body["reminder_phone"], body["visit_note"],
    )
    return {"id": appointment_id}


@app.post("/appointments/{id}/check-in")
async def check_in(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(400, "invalid input")
    appointment = app.state.appointments.get(id)
    if appointment is None:
        return error(404, "appointment not found")
    body = await json_object(request)
    if body is None or type(body.get("arrival_status")) is not str:
        return error(400, "invalid input")
    if body["arrival_status"] not in ("arrived", "deferred"):
        return error(400, "arrival_status must be one of: arrived, deferred")
    if appointment["arrival_status"] != "booked":
        return error(400, "appointment already checked in")
    appointment["arrival_status"] = body["arrival_status"]
    log.info("check-in recorded id=%s", id)
    return {"id": id, "arrival_status": appointment["arrival_status"]}


@app.get("/admin/appointments/{id}")
async def admin_appointment(id: int):
    appointment = app.state.appointments.get(id)
    if appointment is None:
        return error(404, "appointment not found")
    return appointment.copy()
