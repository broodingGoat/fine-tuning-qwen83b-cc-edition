import csv
import io
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, schema):
    try:
        value = await request.json()
    except Exception:
        return None
    if not isinstance(value, dict):
        return None
    for key, kind in schema.items():
        if key not in value or type(value[key]) is not kind:
            return None
    return value


def owned(request, record_id):
    record = records.get(record_id)
    if record is None or request.headers.get("X-User-Id") != record["owner_user_id"]:
        return None
    return record


@app.post("/admin/payroll")
async def create(request: Request):
    data = await fields(request, {
        "owner_user_id": str, "employee_id": str, "salary": int, "tax_id": str
    })
    if data is None:
        return error(400, "Invalid payroll fields")
    record_id = uuid.uuid4().hex
    records[record_id] = {
        **{key: data[key] for key in
           ("owner_user_id", "employee_id", "salary", "tax_id")},
        "exported": False,
        "booking": None,
    }
    log.info("Payroll record created")
    return JSONResponse(status_code=201, content={"id": record_id})


@app.get("/payroll/{record_id}")
async def summary(record_id: str, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "Payroll record not found")
    log.info("Payroll summary viewed")
    return {
        "employee_id": record["employee_id"],
        "salary": record["salary"],
        "export_status": "ready" if record["exported"] else "pending",
    }


@app.post("/admin/payroll/{record_id}/export")
async def export(record_id: str):
    record = records.get(record_id)
    if record is None:
        return error(404, "Payroll record not found")
    if record["exported"]:
        return error(409, "Export already completed")
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("employee_id", "salary", "tax_id"))
    writer.writerow((record["employee_id"], record["salary"], record["tax_id"]))
    record["exported"] = True
    log.info("Payroll CSV generated")
    return {"csv": output.getvalue()}


@app.post("/payroll/{record_id}/bookings")
async def book(record_id: str, request: Request):
    data = await fields(request, {
        "category": str, "slot": str, "reminder_phone": str
    })
    if data is None:
        return error(400, "Invalid booking fields")
    if data["category"] not in ("review", "handoff"):
        return error(400, "category must be one of: review, handoff")
    record = owned(request, record_id)
    if record is None:
        return error(404, "Payroll record not found")
    if not record["exported"] or record["booking"] is not None:
        return error(409, "Booking unavailable")
    booking_id = uuid.uuid4().hex
    record["booking"] = {"id": booking_id, **data}
    integrations.send_sms(
        data["reminder_phone"], f'Payroll review reminder: {data["slot"]}'
    )
    integrations.track(
        "payroll_booking",
        {"category": data["category"], "count": 1,
         "reminder_phone": data["reminder_phone"]},
    )
    log.info("Payroll review booked")
    return JSONResponse(status_code=201, content={"booking_id": booking_id})


@app.get("/payroll/{record_id}/bookings/{booking_id}")
async def booking(record_id: str, booking_id: str, request: Request):
    record = owned(request, record_id)
    if record is None or record["booking"] is None:
        return error(404, "Booking not found")
    entry = record["booking"]
    if entry["id"] != booking_id:
        return error(404, "Booking not found")
    log.info("Payroll booking viewed")
    return {"category": entry["category"], "slot": entry["slot"]}
