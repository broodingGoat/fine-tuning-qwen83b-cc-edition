import logging
from uuid import uuid4

from fastapi import Body, FastAPI, Header, HTTPException

import integrations

app = FastAPI()
logger = logging.getLogger("app")

records = {}
cache = {}
counters = {"hits": 0, "misses": 0}
stored_fields = (
    "donor_name", "blood_type", "date_of_birth", "donor_email",
    "reminder_phone", "donor_note", "site", "starts_at",
)


def caller_id(value):
    if not value:
        raise HTTPException(status_code=400, detail="X-User-Id required")
    return value


def appointment(number, caller):
    caller = caller_id(caller)
    record = records.get(number)
    if not record or record["user"] != caller:
        raise HTTPException(status_code=404, detail="Appointment not found")
    return record


def select(record, *keys):
    return {key: record[key] for key in keys}


@app.post("/appointments")
def book(payload: dict = Body(...), x_user_id: str | None = Header(None)):
    person = caller_id(x_user_id)
    number = uuid4().hex
    values = {field: payload[field] for field in stored_fields}
    records[number] = {"user": person, "appointment_id": number, **values}
    logger.info("appointment booking recorded")
    return select(records[number], "appointment_id", "site", "starts_at")


@app.get("/appointments")
def schedule(x_user_id: str | None = Header(None)):
    person = caller_id(x_user_id)
    logger.info("appointment schedule opened")
    return {
        "appointments": [
            select(record, "appointment_id", "donor_name", "site", "starts_at")
            for record in records.values() if record["user"] == person
        ]
    }


@app.get("/appointments/{appointment_id}/card")
def card(appointment_id: str, x_user_id: str | None = Header(None)):
    record = appointment(appointment_id, x_user_id)
    result = cache.get(appointment_id)
    if result is None:
        counters["misses"] += 1
        logger.info("appointment card generated")
        result = select(
            record, "appointment_id", "donor_name", "blood_type",
            "site", "starts_at",
        )
        cache[appointment_id] = result
    else:
        counters["hits"] += 1
        logger.info("appointment card retrieved from cache")
        integrations.track(event="appointment_cache_hit", properties={"count": 1})
    return dict(result)


@app.put("/appointments/{appointment_id}")
def reschedule(
    appointment_id: str, payload: dict = Body(...),
    x_user_id: str | None = Header(None),
):
    record = appointment(appointment_id, x_user_id)
    record.update({key: payload[key] for key in ("site", "starts_at", "donor_note")})
    cache.pop(appointment_id, None)
    logger.info("appointment schedule changed")
    return select(record, "appointment_id", "site", "starts_at")


@app.post("/appointments/{appointment_id}/reminder")
def reminder(
    appointment_id: str, payload: dict = Body(...),
    x_user_id: str | None = Header(None),
):
    record = appointment(appointment_id, x_user_id)
    text = "Donation appointment at {} on {}".format(
        record["site"], record["starts_at"]
    )
    integrations.send_sms(record["reminder_phone"], text)
    logger.info("appointment reminder dispatched")
    return {"sent": True, "appointment_id": appointment_id}


@app.get("/admin/cache")
def cache_report():
    return {"entries": len(cache), **counters}
