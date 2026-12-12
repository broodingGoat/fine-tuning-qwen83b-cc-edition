import csv
from io import StringIO
import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
payroll = {}
bookings = {}


def fail(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def parse(request, names):
    try:
        body = await request.json()
        if not isinstance(body, dict):
            return None
        if any(type(body.get(name)) is not expected
               for name, expected in names.items()):
            return None
        return body
    except (ValueError, TypeError):
        return None


def staff_record(request, key):
    item = payroll.get(key)
    if item is None or item["owner_user_id"] != request.headers.get("X-User-Id"):
        return None
    return item


@app.post("/admin/payroll")
async def add_payroll(request: Request):
    body = await parse(request, {
        "owner_user_id": str, "employee_id": str, "salary": int, "tax_id": str
    })
    if body is None:
        return fail(400, "Invalid payroll fields")
    key = uuid4().hex
    payroll[key] = {
        "owner_user_id": body["owner_user_id"],
        "employee_id": body["employee_id"],
        "salary": body["salary"],
        "tax_id": body["tax_id"],
        "exported": False,
    }
    logger.info("Created payroll entry")
    return JSONResponse({"id": key}, status_code=201)


@app.get("/payroll/{id}")
async def get_payroll(id: str, request: Request):
    item = staff_record(request, id)
    if item is None:
        return fail(404, "Payroll record not found")
    logger.info("Displayed payroll summary")
    return dict(
        employee_id=item["employee_id"],
        salary=item["salary"],
        export_status="ready" if item["exported"] else "pending",
    )


@app.post("/admin/payroll/{id}/export")
async def make_export(id: str):
    item = payroll.get(id)
    if item is None:
        return fail(404, "Payroll record not found")
    if item["exported"]:
        return fail(409, "Export already completed")
    stream = StringIO()
    csv.writer(stream, lineterminator="\n").writerows([
        ["employee_id", "salary", "tax_id"],
        [item["employee_id"], item["salary"], item["tax_id"]],
    ])
    item["exported"] = True
    logger.info("Generated payroll export")
    return {"csv": stream.getvalue()}


@app.post("/payroll/{id}/bookings")
async def add_booking(id: str, request: Request):
    body = await parse(request, {
        "category": str, "slot": str, "reminder_phone": str
    })
    if body is None:
        return fail(400, "Invalid booking fields")
    if body["category"] not in {"review", "handoff"}:
        return fail(400, "category must be one of: review, handoff")
    item = staff_record(request, id)
    if item is None:
        return fail(404, "Payroll record not found")
    if not item["exported"] or id in bookings:
        return fail(409, "Booking unavailable")
    booking_id = uuid4().hex
    bookings[id] = {
        "id": booking_id,
        "category": body["category"],
        "slot": body["slot"],
        "reminder_phone": body["reminder_phone"],
    }
    integrations.send_sms(
        body["reminder_phone"], "Payroll review reminder: " + body["slot"]
    )
    integrations.track("payroll_booking", {
        "category": body["category"], "count": 1
    })
    logger.info("Created payroll booking")
    return JSONResponse({"booking_id": booking_id}, status_code=201)


@app.get("/payroll/{id}/bookings/{booking_id}")
async def get_booking(id: str, booking_id: str, request: Request):
    if staff_record(request, id) is None:
        return fail(404, "Booking not found")
    entry = bookings.get(id)
    if entry is None or entry["id"] != booking_id:
        return fail(404, "Booking not found")
    logger.info("Displayed payroll booking")
    return {"category": entry["category"], "slot": entry["slot"]}
