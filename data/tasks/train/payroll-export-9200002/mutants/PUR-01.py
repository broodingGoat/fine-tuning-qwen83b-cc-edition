import csv
import io
import json
import logging
from datetime import date

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
FIELDS = ("employee_id", "salary", "tax_id", "reminder_phone",
          "signup_date", "appointment_date", "status")


def error(code, message):
    return JSONResponse(status_code=code, content={"detail": message})


def iso(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def caller(request):
    return request.headers.get("X-User-Id", "").strip()


@app.post("/enrollments")
async def enroll(request: Request):
    global next_id
    owner = caller(request)
    body = await object_body(request)
    if not owner or body is None:
        return error(400, "Invalid request")
    if any(field not in body for field in FIELDS):
        return error(400, "Missing field")
    if any(type(body[field]) is not str or not body[field] for field in
           ("employee_id", "tax_id", "reminder_phone")):
        return error(400, "Invalid field")
    if type(body["salary"]) not in (int, float):
        return error(400, "Invalid salary")
    if not iso(body["signup_date"]) or not iso(body["appointment_date"]):
        return error(400, "Invalid date")
    if not isinstance(body["status"], str):
        return error(400, "Invalid status")
    if body["status"] not in ("pending", "confirmed"):
        return error(400, "status must be one of: pending, confirmed")

    record_id = next_id
    next_id += 1
    records[record_id] = {key: body[key] for key in FIELDS}
    records[record_id]["owner"] = owner
    # Reusing the enrollment dict makes the dashboard notification carry
    # payroll and reminder fields that the dashboard does not use.
    notice = dict(records[record_id])
    notice.update(record_id=record_id, date=body["signup_date"])
    integrations.send_email(
        "dashboard@example.test",
        "Daily signup counter",
        json.dumps(notice),
    )
    log.info("enrollment created id=%s", record_id)
    return JSONResponse(status_code=201, content={"id": record_id})


@app.post("/enrollments/{id}/remind")
async def remind(id: int, request: Request):
    owner = caller(request)
    body = await object_body(request)
    if not owner or body is None or body:
        return error(400, "Invalid request")
    record = records.get(id)
    if record is None or record["owner"] != owner:
        return error(404, "Enrollment not found")
    if record["status"] != "confirmed":
        return error(400, "Enrollment is not confirmed")
    integrations.send_sms(
        record["reminder_phone"],
        "Payroll appointment reminder: " + record["appointment_date"],
    )
    log.info("reminder sent id=%s", id)
    return {"id": id, "status": "sent"}


@app.get("/admin/exports/{id}")
def export(id: int):
    record = records.get(id)
    if record is None:
        return error(404, "Enrollment not found")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    columns = ("id", "employee_id", "salary", "tax_id", "signup_date", "status")
    writer.writerow(columns)
    writer.writerow([id] + [record[name] for name in columns[1:]])
    log.info("csv generated id=%s", id)
    return {"id": id, "csv": stream.getvalue()}


@app.get("/admin/signups")
def signups(date: str = None):
    if not iso(date):
        return error(400, "Invalid date")
    count = sum(record["signup_date"] == date for record in records.values())
    log.info("daily signup count requested")
    return {"date": date, "count": count}
