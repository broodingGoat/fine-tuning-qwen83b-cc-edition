import logging
from dataclasses import dataclass, asdict

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
bookings = []
CREATION = ("donor_name", "blood_type", "dob", "donor_email",
            "contact_phone", "appointment_day", "collection_site")
VALID = {"blood_type": ["A+", "O+"], "status": ["scheduled", "completed"]}
DETAIL = ("id", "donor_name", "blood_type", "dob", "appointment_day", "status")


@dataclass
class Appointment:
    id: int
    owner: str
    donor_name: str
    blood_type: str
    dob: str
    donor_email: str
    contact_phone: str
    appointment_day: str
    collection_site: str
    status: str = "scheduled"

    def view(self, names):
        data = asdict(self)
        return {name: data[name] for name in names}


def failure(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def parse(request, required):
    try:
        data = await request.json()
    except Exception:
        return None, "invalid JSON object"
    if not isinstance(data, dict):
        return None, "invalid JSON object"
    if any(key not in data for key in required):
        return None, "invalid or missing field"
    if any(key not in CREATION + ("status",) or type(value) is not str
           for key, value in data.items()):
        return None, "invalid field"
    for key in required:
        if type(data[key]) is not str:
            return None, "invalid or missing field"
    for key, options in VALID.items():
        if key in data and data[key] not in options:
            return None, f"{key} must be one of: {', '.join(options)}"
    return data, None


def find(number, owner):
    return next((b for b in bookings if b.id == number and b.owner == owner), None)


@app.post("/appointments")
async def reserve(request: Request, x_user_id: str = Header(default="")):
    data, issue = await parse(request, CREATION)
    if issue:
        return failure(400, issue)
    booking = Appointment(id=len(bookings) + 1, owner=x_user_id,
                          **{key: data[key] for key in CREATION})
    bookings.append(booking)
    logger.info("created appointment %s", booking.id)
    return JSONResponse({"id": booking.id}, status_code=201)


@app.get("/appointments")
def my_appointments(x_user_id: str = Header(default="")):
    logger.info("appointment list requested")
    return {"appointments": [b.view(("id", "donor_name", "appointment_day"))
                             for b in bookings if b.owner == x_user_id]}


@app.get("/appointments/search")
def look_up(blood_type: str = "", x_user_id: str = Header(default="")):
    if blood_type not in VALID["blood_type"]:
        return failure(400, "blood_type must be one of: A+, O+")
    logger.info("appointment search requested")
    return {"appointments": [b.view(("id", "blood_type", "collection_site"))
                             for b in bookings
                             if b.owner == x_user_id and b.blood_type == blood_type]}


@app.get("/appointments/{appointment_id}")
def get_appointment(appointment_id: int, x_user_id: str = Header(default="")):
    booking = find(appointment_id, x_user_id)
    if booking is None:
        return failure(404, "appointment not found")
    logger.info("viewed appointment %s", appointment_id)
    return booking.view(DETAIL)


@app.patch("/appointments/{appointment_id}")
async def revise(appointment_id: int, request: Request,
                 x_user_id: str = Header(default="")):
    booking = find(appointment_id, x_user_id)
    if booking is None:
        return failure(404, "appointment not found")
    updates, issue = await parse(request, ())
    if issue:
        return failure(400, issue)
    if booking.status == "completed":
        return failure(409, "appointment is completed")
    for key, value in updates.items():
        setattr(booking, key, value)
    logger.info("revised appointment %s", appointment_id)
    return booking.view(DETAIL)


@app.get("/admin/appointments")
def staff_overview():
    logger.info("staff appointment overview requested")
    return {"appointments": [b.view(("id", "donor_name", "collection_site", "status"))
                             for b in bookings]}
