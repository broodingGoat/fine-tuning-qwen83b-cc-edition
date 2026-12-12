import csv
import io
import json
import logging
from datetime import date as CalendarDate

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
store = []
COLUMN_NAMES = ["id", "employee_id", "salary", "tax_id", "signup_date", "status"]


class InvalidInput(Exception):
    def __init__(self, message="Invalid request"):
        self.message = message


@app.exception_handler(InvalidInput)
async def invalid_handler(request, exc):
    return JSONResponse({"detail": exc.message}, status_code=400)


def valid_date(value):
    if type(value) is not str:
        return False
    try:
        parsed = CalendarDate.fromisoformat(value)
    except ValueError:
        return False
    return parsed.isoformat() == value


async def read_json(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InvalidInput()
    if type(value) is not dict:
        raise InvalidInput()
    return value


def find(identifier):
    for entry in store:
        if entry["id"] == identifier:
            return entry
    return None


def absent():
    return JSONResponse({"detail": "Enrollment not found"}, status_code=404)


def user_id(request):
    value = request.headers.get("X-User-Id")
    if not value or not value.strip():
        raise InvalidInput("Missing caller")
    return value.strip()


@app.post("/enrollments", status_code=201)
async def add(request: Request):
    owner = user_id(request)
    data = await read_json(request)
    text_fields = ("employee_id", "tax_id", "reminder_phone")
    for name in text_fields:
        if type(data.get(name)) is not str or not data[name]:
            raise InvalidInput("Invalid field")
    if type(data.get("salary")) not in (int, float):
        raise InvalidInput("Invalid salary")
    for name in ("signup_date", "appointment_date"):
        if not valid_date(data.get(name)):
            raise InvalidInput("Invalid date")
    status = data.get("status")
    if type(status) is not str:
        raise InvalidInput("Invalid status")
    if status not in ("pending", "confirmed"):
        raise InvalidInput("status must be one of: pending, confirmed")

    identifier = len(store) + 1
    entry = dict(data)
    entry.update(id=identifier, owner=owner)
    store.append(entry)
    notice = {"record_id": identifier, "date": entry["signup_date"],
              "status": entry["status"]}
    integrations.send_email("dashboard@example.test",
                            "Daily signup counter", json.dumps(notice))
    logger.info("signup recorded id=%d", identifier)
    return {"id": identifier}


@app.post("/enrollments/{id}/remind")
async def send_reminder(id: int, request: Request):
    owner = user_id(request)
    if await read_json(request) != {}:
        raise InvalidInput()
    entry = find(id)
    if entry is None or entry["owner"] != owner:
        return absent()
    if entry["status"] != "confirmed":
        raise InvalidInput("Enrollment is not confirmed")
    integrations.send_sms(
        entry["reminder_phone"],
        f"Payroll appointment reminder: {entry['appointment_date']}",
    )
    logger.info("appointment reminder sent id=%d", id)
    return {"id": id, "status": "sent"}


@app.get("/admin/exports/{id}")
def one_csv(id: int):
    entry = find(id)
    if entry is None:
        return absent()
    output = io.StringIO(newline="")
    csv_writer = csv.DictWriter(output, fieldnames=COLUMN_NAMES,
                                lineterminator="\n")
    csv_writer.writeheader()
    csv_writer.writerow({key: entry[key] for key in COLUMN_NAMES})
    logger.info("export prepared id=%d", id)
    return {"id": id, "csv": output.getvalue()}


@app.get("/admin/signups")
def dashboard(date: str = None):
    if not valid_date(date):
        raise InvalidInput("Invalid date")
    total = len([entry for entry in store if entry["signup_date"] == date])
    logger.info("dashboard count requested")
    return {"date": date, "count": total}
