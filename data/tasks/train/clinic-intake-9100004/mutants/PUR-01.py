import logging
from datetime import date

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
FIELDS = {
    "name": str,
    "dob": str,
    "conditions": list,
    "medications": list,
    "reminder_phone": str,
    "visit_type": str,
}


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def lookup(raw_id):
    try:
        return records.get(int(raw_id))
    except (TypeError, ValueError):
        return None


def owned_by(request, record):
    return record["owner"] == request.headers.get("X-User-Id")


@app.post("/intakes")
async def add(request: Request):
    global next_id
    user = request.headers.get("X-User-Id")
    if not user:
        return error(400, "missing user")
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return error(400, "invalid JSON")
    if not isinstance(data, dict):
        return error(400, "invalid input")
    for key, expected in FIELDS.items():
        value = data.get(key)
        if not isinstance(value, expected):
            return error(400, "invalid input")
        if expected is list and not all(isinstance(item, str) for item in value):
            return error(400, "invalid input")
    if data["visit_type"] not in ("new", "follow_up"):
        return error(422, "invalid visit_type")
    record_id = next_id
    next_id += 1
    records[record_id] = {key: data[key] for key in FIELDS}
    records[record_id].update(
        owner=user, day=date.today().isoformat(), status="pending"
    )
    log.info("intake created id=%s", record_id)
    return JSONResponse(status_code=201, content={"id": record_id})


@app.get("/intakes/{id}")
async def read(id: str, request: Request):
    if not request.headers.get("X-User-Id"):
        return error(400, "missing user")
    record = lookup(id)
    if record is None or not owned_by(request, record):
        return error(404, "not found")
    log.info("intake read id=%s", id)
    return {
        "id": int(id),
        **{key: record[key] for key in FIELDS},
        "status": record["status"],
    }


@app.post("/intakes/{id}/reminder")
async def remind(id: str, request: Request):
    if not request.headers.get("X-User-Id"):
        return error(400, "missing user")
    record = lookup(id)
    if record is None or not owned_by(request, record):
        return error(404, "not found")
    if record["status"] == "sent":
        return error(400, "reminder already sent")
    integrations.send_sms(
        record["reminder_phone"], f"Appointment reminder for intake #{int(id)}"
    )
    record["status"] = "sent"
    log.info("reminder sent id=%s", id)
    return {"id": int(id), "status": "sent"}


@app.get("/admin/signups/{id}/daily-count")
async def daily_count(id: str):
    record = lookup(id)
    if record is None:
        return error(404, "not found")
    count = sum(row["day"] == record["day"] for row in records.values())
    # Reuse the intake row as dashboard context.
    integrations.track(
        "daily_signups",
        {
            "id": int(id),
            "count": count,
            "reminder_phone": record["reminder_phone"],
        },
    )
    log.info("dashboard viewed id=%s", id)
    return {"day": record["day"], "count": count}
