import logging
from datetime import date, timedelta

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
DONORS = {}
APPOINTMENTS = {}
DELIVERIES = []
LAST_RUN = None
NEXT_APPOINTMENT = 1
BLOOD_TYPES = "A+, A-, B+, B-, AB+, AB-, O+, O-"


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "Invalid request"})


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def fields(request, required):
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return None
    if not isinstance(body, dict):
        return None
    for key, kind in required.items():
        value = body.get(key)
        if kind is int:
            if type(value) is not int:
                return None
        elif not isinstance(value, str) or not value:
            return None
        if kind == "date":
            try:
                if len(value) != 10:
                    return None
                date.fromisoformat(value)
            except ValueError:
                return None
    return body


@app.post("/donors")
async def create_donor(request: Request, x_user_id: str = Header(...)):
    body = await fields(
        request, {"name": str, "blood_type": str, "dob": "date", "reminder_phone": str}
    )
    if body is None:
        try:
            submitted = await request.json()
            if isinstance(submitted, dict) and isinstance(submitted.get("dob"), str):
                return error(422, f"Invalid dob: {submitted['dob']}")
        except (ValueError, TypeError):
            pass
        return error(422, "Invalid request")
    if body["blood_type"] not in BLOOD_TYPES.split(", "):
        return error(400, f"blood_type must be one of: {BLOOD_TYPES}")
    identifier = len(DONORS) + 1
    DONORS[identifier] = {
        "id": identifier,
        "user_id": x_user_id,
        "name": body["name"],
        "blood_type": body["blood_type"],
        "dob": body["dob"],
        "reminder_phone": body["reminder_phone"],
    }
    log.info("donor created")
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/donors/{donor_id}")
def get_donor(donor_id: int, x_user_id: str = Header(...)):
    row = DONORS.get(donor_id)
    if row is None or row["user_id"] != x_user_id:
        return error(404, "Not found")
    return {key: row[key] for key in ("id", "name", "blood_type", "dob", "reminder_phone")}


@app.post("/appointments")
async def create_appointment(request: Request, x_user_id: str = Header(...)):
    global NEXT_APPOINTMENT
    body = await fields(request, {"donor_id": int, "session_date": "date", "site": str})
    if body is None:
        return error(422, "Invalid request")
    donor = DONORS.get(body["donor_id"])
    if donor is None or donor["user_id"] != x_user_id:
        return error(404, "Not found")
    identifier = NEXT_APPOINTMENT
    NEXT_APPOINTMENT += 1
    APPOINTMENTS[identifier] = {
        "id": identifier,
        "donor_id": body["donor_id"],
        "session_date": body["session_date"],
        "site": body["site"],
    }
    integrations.send_sms(
        donor["reminder_phone"],
        f"Booking confirmed for {body['session_date']} at {body['site']}.",
    )
    DELIVERIES.append({
        "service": "sms",
        "appointment_id": identifier,
        "donor_id": donor["id"],
    })
    log.info("appointment created")
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/appointments/{appointment_id}")
def get_appointment(appointment_id: int, x_user_id: str = Header(...)):
    row = APPOINTMENTS.get(appointment_id)
    if row is None or DONORS[row["donor_id"]]["user_id"] != x_user_id:
        return error(404, "Not found")
    return row.copy()


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    donors = [row.copy() for row in DONORS.values() if row["user_id"] == x_user_id]
    owned = {row["id"] for row in donors}
    return {
        "donors": donors,
        "appointments": [
            row.copy() for row in APPOINTMENTS.values() if row["donor_id"] in owned
        ],
        "deliveries": [
            {"service": row["service"], "appointment_id": row["appointment_id"]}
            for row in DELIVERIES if row["donor_id"] in owned
        ],
    }


@app.post("/admin/retention/run")
async def retention(request: Request):
    global LAST_RUN
    body = await fields(request, {"today": "date"})
    if body is None:
        return error(422, "Invalid request")
    today = date.fromisoformat(body["today"])
    if LAST_RUN is not None and today <= LAST_RUN:
        return error(409, "Retention run date must be later")
    cutoff = today - timedelta(days=30)
    expired = [
        identifier
        for identifier, row in APPOINTMENTS.items()
        if date.fromisoformat(row["session_date"]) < cutoff
    ]
    for identifier in expired:
        del APPOINTMENTS[identifier]
    LAST_RUN = today
    log.info("retention run completed")
    return {"today": body["today"], "removed_appointments": len(expired)}
