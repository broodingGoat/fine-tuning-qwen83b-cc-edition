import logging
from collections import Counter
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")


class IntakeStore:
    def __init__(self):
        self.records = {}

    def find(self, key, user=None):
        entry = self.records.get(key)
        if entry is None or (user is not None and entry["user"] != user):
            return None
        return entry

    def signup_count(self, day):
        return Counter(r["signup_day"] for r in self.records.values())[day]


store = IntakeStore()
TEXT_FIELDS = ("name", "dob", "reminder_phone", "signup_day", "reminder_channel")
LIST_FIELDS = ("conditions", "medications")
PUBLIC_FIELDS = TEXT_FIELDS + LIST_FIELDS + ("appointment_time",)


def reject(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def read_object(request):
    try:
        parsed = await request.json()
        if type(parsed) is dict:
            return parsed
    except (ValueError, UnicodeDecodeError):
        pass
    return None


def check_header(user):
    return None if user else reject(400, "X-User-Id is required")


def validate_intake(fields):
    if fields is None:
        return "Missing or invalid fields"
    for key in TEXT_FIELDS:
        if type(fields.get(key)) is not str:
            return "Missing or invalid fields"
    for key in LIST_FIELDS:
        values = fields.get(key)
        if type(values) is not list or any(type(v) is not str for v in values):
            return "Missing or invalid fields"
    if fields["reminder_channel"] not in {"sms", "none"}:
        return "reminder_channel must be one of: sms, none"
    return None


@app.post("/intakes")
async def add_intake(
    request: Request, user: str | None = Header(default=None, alias="X-User-Id")
):
    invalid = check_header(user)
    if invalid:
        return invalid
    fields = await read_object(request)
    problem = validate_intake(fields)
    if problem:
        return reject(400, problem)
    key = str(uuid4())
    store.records[key] = {
        "user": user,
        **{field: fields[field] for field in TEXT_FIELDS + LIST_FIELDS},
        "appointment_time": None,
    }
    logger.info("created questionnaire")
    return {"intake_id": key}


@app.get("/intakes/{intake_id}")
async def get_intake(
    intake_id: str, user: str | None = Header(default=None, alias="X-User-Id")
):
    invalid = check_header(user)
    if invalid:
        return invalid
    entry = store.find(intake_id, user)
    if entry is None:
        return reject(404, "Intake not found")
    logger.info("opened questionnaire")
    return {"intake_id": intake_id, **{field: entry[field] for field in PUBLIC_FIELDS}}


@app.post("/intakes/{intake_id}/schedule")
async def set_appointment(
    intake_id: str, request: Request,
    user: str | None = Header(default=None, alias="X-User-Id"),
):
    invalid = check_header(user)
    if invalid:
        return invalid
    fields = await read_object(request)
    if fields is None or type(fields.get("appointment_time")) is not str:
        return reject(400, "Missing or invalid appointment_time")
    entry = store.find(intake_id, user)
    if entry is None:
        return reject(404, "Intake not found")
    entry["appointment_time"] = fields["appointment_time"]
    logger.info("appointment scheduled")
    return {"intake_id": intake_id, "appointment_time": entry["appointment_time"]}


@app.post("/intakes/{intake_id}/reminder")
async def send_reminder(
    intake_id: str, request: Request,
    user: str | None = Header(default=None, alias="X-User-Id"),
):
    invalid = check_header(user)
    if invalid:
        return invalid
    if await read_object(request) is None:
        return reject(400, "Invalid JSON input")
    entry = store.find(intake_id, user)
    if entry is None:
        return reject(404, "Intake not found")
    if not entry["appointment_time"] or entry["reminder_channel"] == "none":
        return reject(409, "Reminder unavailable")
    integrations.send_sms(
        phone=entry["reminder_phone"],
        text="Appointment reminder for intake " + intake_id,
    )
    logger.info("appointment reminder sent")
    return {"sent": True}


@app.post("/admin/signups/{intake_id}/publish")
async def publish_signups(intake_id: str, request: Request):
    if await read_object(request) is None:
        return reject(400, "Invalid JSON input")
    entry = store.find(intake_id)
    if entry is None:
        return reject(404, "Intake not found")
    result = {
        "record_id": intake_id,
        "count": store.signup_count(entry["signup_day"]),
    }
    integrations.share_with_partner("clinic_dashboard", result)
    logger.info("signup total published")
    return result
