import csv
from datetime import date
from io import StringIO
from itertools import count
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
sequence = count(1)
exports = {}
required = (
    "employee_id",
    "salary",
    "tax_id",
    "reminder_phone",
    "appointment_day",
    "export_format",
)


def error(code, text):
    return JSONResponse({"error": text}, status_code=code)


def lookup(export_id, staff=None):
    item = exports.get(export_id)
    if item is None or (staff is not None and item["staff"] != staff):
        return None
    return item


@app.post("/exports")
async def add(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "X-User-Id is required")
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return error(400, "Invalid export request")
    if not isinstance(payload, dict) or any(key not in payload for key in required):
        return error(400, "Invalid export request")
    for key in required:
        wanted = int if key == "salary" else str
        if type(payload[key]) is not wanted:
            return error(400, "Invalid export request")
    if payload["export_format"] not in {"standard", "compact"}:
        return error(400, "export_format must be one of: standard, compact")
    export_id = next(sequence)
    exports[export_id] = {
        "staff": x_user_id,
        "values": tuple(payload[key] for key in required),
        "day": date.today().isoformat(),
        "done": False,
    }
    log.info("Export request created: %d", export_id)
    return {"id": export_id}


@app.get("/exports/{id}/csv")
def csv_file(id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "X-User-Id is required")
    item = lookup(id, x_user_id)
    if item is None:
        return error(404, "Export not found")
    employee, salary, tax_id, phone, appointment, kind = item["values"]
    names = ["employee_id", "salary"]
    values = [employee, salary]
    if kind == "standard":
        names.append("tax_id")
        values.append(tax_id)
    stream = StringIO()
    rows = csv.writer(stream, lineterminator="\n")
    rows.writerow(names)
    rows.writerow(values)
    log.info("CSV generated: %d", id)
    return {"id": id, "csv": stream.getvalue()}


@app.post("/exports/{id}/reminder")
def reminder(id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "X-User-Id is required")
    item = lookup(id, x_user_id)
    if item is None:
        return error(404, "Export not found")
    if item["done"]:
        return error(409, "Export already finalized")
    phone = item["values"][3]
    appointment = item["values"][4]
    integrations.send_sms(
        phone, "Payroll review appointment for export %d on %s" % (id, appointment)
    )
    log.info("Reminder sent: %d", id)
    return {"id": id, "status": "sent"}


@app.post("/exports/{id}/finalize")
def finish(id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "X-User-Id is required")
    item = lookup(id, x_user_id)
    if item is None:
        return error(404, "Export not found")
    if item["done"]:
        return error(409, "Export already finalized")
    item["done"] = True
    log.info("Export finalized: %d", id)
    return {"id": id, "status": "finalized"}


@app.get("/admin/signups/{id}")
def dashboard(id: int):
    item = lookup(id)
    if item is None:
        return error(404, "Export not found")
    day = item["day"]
    total = sum(entry["day"] == day for entry in exports.values())
    integrations.share_with_partner(
        "payroll-dashboard", {"record_id": id, "count": total}
    )
    log.info("Daily counter viewed for export %d", id)
    return {"id": id, "day": day, "count": total}
