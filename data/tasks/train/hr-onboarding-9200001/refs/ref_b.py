import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
employees = {}
weekly = {}
REQUIRED = {
    "employee_name",
    "social_security_number",
    "payroll_routing_number",
    "payroll_account_number",
    "home_address",
    "orientation_reminder_phone",
    "orientation_slot",
    "phase",
}


def reply(code, payload):
    return JSONResponse(status_code=code, content=payload)


def problem(code, text):
    return reply(code, {"detail": text})


async def read_json(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeError):
        return None
    return result if type(result) is dict else None


def caller(request):
    header = request.headers.get("X-User-Id", "")
    return header if header.strip() else None


def accessible(form_id, request):
    item = employees.get(form_id)
    if item and item["user"] == caller(request):
        return item
    return None


@app.post("/onboarding")
async def new_onboarding(request: Request):
    person = caller(request)
    values = await read_json(request)
    if not person or values is None:
        return problem(400, "Invalid request")
    for field in REQUIRED:
        if type(values.get(field)) is not str or not values[field].strip():
            return problem(400, "Invalid request")
    if values["phase"] not in {"ready", "draft"}:
        return problem(422, "invalid phase")

    identifier = uuid.uuid4().hex
    saved = {key: values[key] for key in REQUIRED}
    saved["user"] = person
    employees[identifier] = saved
    logger.info("created onboarding form %s", identifier)
    return reply(201, {"id": identifier})


@app.get("/onboarding/{id}")
async def onboarding_details(id: str, request: Request):
    if not caller(request):
        return problem(400, "Invalid request")
    item = accessible(id, request)
    if item is None:
        return problem(404, "Form not found")
    logger.info("viewed onboarding form %s", id)
    return {
        "id": id,
        "employee_name": item["employee_name"],
        "orientation_slot": item["orientation_slot"],
        "phase": item["phase"],
    }


@app.post("/onboarding/{id}/reminder")
async def send_orientation_reminder(id: str, request: Request):
    values = await read_json(request)
    if not caller(request) or values is None:
        return problem(400, "Invalid request")
    item = accessible(id, request)
    if item is None:
        return problem(404, "Form not found")
    if item["phase"] == "draft":
        return problem(409, "Form is not ready")
    text = "Orientation appointment reminder for form {}.".format(id)
    integrations.send_sms(item["orientation_reminder_phone"], text)
    logger.info("sent orientation reminder %s", id)
    return {"id": id, "status": "sent"}


@app.post("/admin/reports")
async def make_report(request: Request):
    values = await read_json(request)
    if values is None or type(values.get("week")) is not str or not values["week"].strip():
        return problem(400, "Invalid request")
    if values["week"] in weekly:
        return problem(409, "Report already exists")

    identifier = uuid.uuid4().hex
    total = len([item for item in employees.values() if item["phase"] == "ready"])
    result = {"id": identifier, "count": total}
    weekly[values["week"]] = result
    integrations.share_with_partner("onboarding-ops", result.copy())
    logger.info("created weekly report %s", identifier)
    return reply(201, result)
