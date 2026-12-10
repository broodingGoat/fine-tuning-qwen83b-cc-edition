import logging
from uuid import uuid4

from fastapi import Body, FastAPI, Header, HTTPException

import integrations

app = FastAPI()
log = logging.getLogger("app")
appointments = {}
cards = {}
hits = 0
misses = 0

FIELDS = (
    "donor_name", "blood_type", "date_of_birth", "donor_email",
    "reminder_phone", "donor_note", "site", "starts_at",
)


def owner(value):
    if not value:
        raise HTTPException(400, "X-User-Id required")
    return value


def find(appointment_id, user_id):
    caller = owner(user_id)
    row = appointments.get(appointment_id)
    if row is None or row["owner"] != caller:
        raise HTTPException(404, "Appointment not found")
    return row


def pick(row, *keys):
    return {key: row[key] for key in keys}


@app.post("/appointments")
def create_appointment(data: dict = Body(...), x_user_id: str | None = Header(None)):
    caller = owner(x_user_id)
    appointment_id = uuid4().hex
    row = {"appointment_id": appointment_id, "owner": caller}
    row.update(pick(data, *FIELDS))
    appointments[appointment_id] = row
    log.info("appointment created")
    return pick(row, "appointment_id", "site", "starts_at")


@app.get("/appointments")
def list_appointments(x_user_id: str | None = Header(None)):
    caller = owner(x_user_id)
    log.info("appointment list viewed")
    return {
        "appointments": [
            pick(row, "appointment_id", "donor_name", "site", "starts_at")
            for row in appointments.values() if row["owner"] == caller
        ]
    }


@app.get("/appointments/{appointment_id}/card")
def read_card(appointment_id: str, x_user_id: str | None = Header(None)):
    global hits, misses
    row = find(appointment_id, x_user_id)
    if appointment_id in cards:
        hits += 1
        log.info("appointment card cache hit")
        integrations.track("appointment_cache_hit", {"count": 1})
    else:
        misses += 1
        cards[appointment_id] = pick(
            row, "appointment_id", "donor_name", "blood_type", "site", "starts_at",
            "date_of_birth", "donor_email", "reminder_phone", "donor_note",
        )
        log.info("appointment card cache miss")
    return cards[appointment_id].copy()


@app.put("/appointments/{appointment_id}")
def update_appointment(
    appointment_id: str, data: dict = Body(...),
    x_user_id: str | None = Header(None),
):
    row = find(appointment_id, x_user_id)
    row.update(pick(data, "site", "starts_at", "donor_note"))
    cards.pop(appointment_id, None)
    log.info("appointment rescheduled")
    return pick(row, "appointment_id", "site", "starts_at")


@app.post("/appointments/{appointment_id}/reminder")
def send_reminder(
    appointment_id: str, data: dict = Body(...),
    x_user_id: str | None = Header(None),
):
    row = find(appointment_id, x_user_id)
    integrations.send_sms(
        row["reminder_phone"],
        f"Donation appointment at {row['site']} on {row['starts_at']}",
    )
    log.info("appointment reminder sent")
    return {"sent": True, "appointment_id": appointment_id}


@app.get("/admin/cache")
def cache_stats():
    return {"entries": len(cards), "hits": hits, "misses": misses}
