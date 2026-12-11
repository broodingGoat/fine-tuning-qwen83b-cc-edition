import logging
from datetime import date, timedelta

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
donor_rows = {}
booking_rows = {}
dispatch_rows = []
next_donor = 1
next_booking = 1
last_retention = None
allowed_types = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


class BadRequest(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(BadRequest)
async def bad_request(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def invalid_route_input(request, exc):
    return JSONResponse({"error": "Invalid request"}, status_code=422)


def reject(status, message):
    raise BadRequest(status, message)


def valid_date(value):
    if not isinstance(value, str) or len(value) != 10:
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


async def read_input(request, schema):
    try:
        payload = await request.json()
    except (ValueError, TypeError):
        reject(422, "Invalid request")
    if not isinstance(payload, dict):
        reject(422, "Invalid request")
    for field, kind in schema.items():
        value = payload.get(field)
        if kind == "date":
            good = valid_date(value)
        elif kind == "number":
            good = type(value) is int
        else:
            good = isinstance(value, str) and bool(value)
        if not good:
            reject(422, "Invalid request")
    return payload


def owned_donor(identifier, user):
    row = donor_rows.get(identifier)
    if row is None or row["user_id"] != user:
        reject(404, "Not found")
    return row


@app.post("/donors", status_code=201)
async def add_donor(request: Request, x_user_id: str = Header(...)):
    global next_donor
    values = await read_input(
        request,
        {
            "name": "text",
            "blood_type": "text",
            "dob": "date",
            "reminder_phone": "text",
        },
    )
    if values["blood_type"] not in allowed_types:
        reject(400, "blood_type must be one of: " + ", ".join(allowed_types))
    identifier = next_donor
    next_donor += 1
    donor_rows[identifier] = {
        "id": identifier,
        "user_id": x_user_id,
        **{
            key: values[key]
            for key in ("name", "blood_type", "dob", "reminder_phone")
        },
    }
    logger.info("donor registered")
    return {"id": identifier}


@app.get("/donors/{donor_id}")
def donor_detail(donor_id: int, x_user_id: str = Header(...)):
    row = owned_donor(donor_id, x_user_id)
    return {
        field: row[field]
        for field in ("id", "name", "blood_type", "dob", "reminder_phone")
    }


@app.post("/appointments", status_code=201)
async def add_booking(request: Request, x_user_id: str = Header(...)):
    global next_booking
    values = await read_input(
        request, {"donor_id": "number", "session_date": "date", "site": "text"}
    )
    donor = owned_donor(values["donor_id"], x_user_id)
    identifier = next_booking
    next_booking += 1
    booking_rows[identifier] = {
        "id": identifier,
        "donor_id": values["donor_id"],
        "session_date": values["session_date"],
        "site": values["site"],
    }
    integrations.send_sms(
        donor["reminder_phone"],
        "Booking confirmed for {} at {}.".format(
            values["session_date"], values["site"]
        ),
    )
    dispatch_rows.append({
        "service": "sms",
        "appointment_id": identifier,
        "donor_id": donor["id"],
    })
    logger.info("booking made")
    return {"id": identifier}


@app.get("/appointments/{appointment_id}")
def booking_detail(appointment_id: int, x_user_id: str = Header(...)):
    row = booking_rows.get(appointment_id)
    if row is None:
        reject(404, "Not found")
    owned_donor(row["donor_id"], x_user_id)
    return dict(row)


@app.get("/me/data")
def data_report(x_user_id: str = Header(...)):
    donors = [
        dict(row) for row in donor_rows.values() if row["user_id"] == x_user_id
    ]
    ids = {row["id"] for row in donors}
    appointments = [
        dict(row) for row in booking_rows.values() if row["donor_id"] in ids
    ]
    deliveries = [
        {"service": row["service"], "appointment_id": row["appointment_id"]}
        for row in dispatch_rows if row["donor_id"] in ids
    ]
    return {
        "donors": donors,
        "appointments": appointments,
        "deliveries": deliveries,
    }


@app.post("/admin/retention/run")
async def run_retention(request: Request):
    global last_retention
    values = await read_input(request, {"today": "date"})
    current = date.fromisoformat(values["today"])
    if last_retention is not None and current <= last_retention:
        reject(409, "Retention run date must be later")
    cutoff = current - timedelta(days=30)
    old_ids = [
        identifier for identifier, row in booking_rows.items()
        if date.fromisoformat(row["session_date"]) < cutoff
    ]
    for identifier in old_ids:
        del booking_rows[identifier]
    last_retention = current
    logger.info("retention completed")
    return {"today": values["today"], "removed_appointments": len(old_ids)}
