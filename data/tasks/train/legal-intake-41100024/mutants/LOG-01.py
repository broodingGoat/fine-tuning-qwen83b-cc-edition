import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
intakes = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(request):
    return request.headers.get("X-User-Id")


def lookup(record_id, user_id):
    record = intakes.get(record_id)
    if record is None or record["owner_id"] != user_id:
        return None
    return record


@app.post("/intakes")
async def create_intake(request: Request):
    global next_id
    user_id = owner(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    body = await body_dict(request)
    fields = ("name", "case_details", "contact_email", "contact_phone")
    if body is None or any(
        not isinstance(body.get(field), str) for field in fields
    ):
        return error(400, "Invalid intake input")
    record_id = next_id
    next_id += 1
    intakes[record_id] = {
        "id": record_id,
        "owner_id": user_id,
        **{field: body[field] for field in fields},
        "status": "open",
        "reminder_count": 0,
        "sent_to": [],
    }
    log.info("intake_created id=%s input=%s", record_id, body)
    return {"id": record_id}


@app.patch("/intakes/{record_id}/status")
async def change_status(record_id: int, request: Request):
    user_id = owner(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    record = lookup(record_id, user_id)
    if record is None:
        return error(404, "Intake not found")
    body = await body_dict(request)
    if body is None or not isinstance(body.get("status"), str):
        return error(400, "Invalid status input")
    if body["status"] not in ("open", "closed"):
        return error(400, "status must be one of: open, closed")
    if record["status"] == "closed":
        return error(400, "Intake is closed")
    record["status"] = body["status"]
    log.info("status_changed id=%s status=%s", record_id, record["status"])
    return {"id": record_id, "status": record["status"]}


@app.post("/intakes/{record_id}/reminder")
async def send_reminder(record_id: int, request: Request):
    user_id = owner(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    record = lookup(record_id, user_id)
    if record is None:
        return error(404, "Intake not found")
    if record["status"] == "closed":
        return error(400, "Intake is closed")
    integrations.send_sms(
        record["contact_phone"], f"Your intake reminder for record {record_id}."
    )
    record["reminder_count"] += 1
    if "sms" not in record["sent_to"]:
        record["sent_to"].append("sms")
    log.info("reminder_sent id=%s count=%s", record_id, record["reminder_count"])
    return {"id": record_id, "reminder_count": record["reminder_count"]}


@app.get("/intakes/{record_id}/data")
async def intake_data(record_id: int, request: Request):
    user_id = owner(request)
    if not user_id:
        return error(400, "X-User-Id is required")
    record = lookup(record_id, user_id)
    if record is None:
        return error(404, "Intake not found")
    return {**record, "sent_to": list(record["sent_to"])}
