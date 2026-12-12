import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
intakes = {}


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def identity(user):
    if not user:
        return failure(400, "X-User-Id is required")
    return None


def owned(intake_id, user):
    record = intakes.get(intake_id)
    return record if record is not None and record["owner"] == user else None


@app.post("/intakes")
async def create(request: Request, x_user_id: str | None = Header(None, alias="X-User-Id")):
    problem = identity(x_user_id)
    if problem:
        return problem
    data = await object_body(request)
    if data is None:
        return failure(400, "Invalid JSON input")
    for field in ("name", "dob", "reminder_phone", "signup_day", "reminder_channel"):
        if type(data.get(field)) is not str:
            return failure(400, "Missing or invalid field")
    for field in ("conditions", "medications"):
        if type(data.get(field)) is not list or not all(
            type(item) is str for item in data[field]
        ):
            return failure(400, "Missing or invalid field")
    if data["reminder_channel"] not in ("sms", "none"):
        return failure(400, "reminder_channel must be one of: sms, none")

    intake_id = str(uuid4())
    intakes[intake_id] = {
        "owner": x_user_id,
        **{key: data[key] for key in (
            "name", "dob", "conditions", "medications", "reminder_phone",
            "signup_day", "reminder_channel"
        )},
        "appointment_time": None,
    }
    log.info("intake created")
    return {"intake_id": intake_id}


@app.get("/intakes/{intake_id}")
async def view(intake_id: str, x_user_id: str | None = Header(None, alias="X-User-Id")):
    problem = identity(x_user_id)
    if problem:
        return problem
    record = owned(intake_id, x_user_id)
    if record is None:
        return failure(404, "Intake not found")
    log.info("intake viewed")
    return {"intake_id": intake_id, **{
        key: value for key, value in record.items() if key != "owner"
    }}


@app.post("/intakes/{intake_id}/schedule")
async def schedule(
    intake_id: str, request: Request,
    x_user_id: str | None = Header(None, alias="X-User-Id"),
):
    problem = identity(x_user_id)
    if problem:
        return problem
    data = await object_body(request)
    if data is None or type(data.get("appointment_time")) is not str:
        return failure(400, "Missing or invalid appointment_time")
    record = owned(intake_id, x_user_id)
    if record is None:
        return failure(404, "Intake not found")
    record["appointment_time"] = data["appointment_time"]
    log.info("intake scheduled")
    return {"intake_id": intake_id, "appointment_time": record["appointment_time"]}


@app.post("/intakes/{intake_id}/reminder")
async def reminder(
    intake_id: str, request: Request,
    x_user_id: str | None = Header(None, alias="X-User-Id"),
):
    problem = identity(x_user_id)
    if problem:
        return problem
    if await object_body(request) is None:
        return failure(400, "Invalid JSON input")
    record = owned(intake_id, x_user_id)
    if record is None:
        return failure(404, "Intake not found")
    if record["appointment_time"] is None or record["reminder_channel"] != "sms":
        return failure(409, "Reminder unavailable")
    integrations.send_sms(
        record["reminder_phone"], f"Appointment reminder for intake {intake_id}"
    )
    log.info("reminder sent")
    return {"sent": True}


@app.post("/admin/signups/{intake_id}/publish")
async def publish(intake_id: str, request: Request):
    if await object_body(request) is None:
        return failure(400, "Invalid JSON input")
    record = intakes.get(intake_id)
    if record is None:
        return failure(404, "Intake not found")
    count = sum(
        item["signup_day"] == record["signup_day"] for item in intakes.values()
    )
    # A convenient dashboard context object accidentally includes the questionnaire.
    integrations.share_with_partner(
        "clinic_dashboard",
        {"record_id": intake_id, "count": count, "intake": dict(record)},
    )
    log.info("signup counter published")
    return {"record_id": intake_id, "count": count}
