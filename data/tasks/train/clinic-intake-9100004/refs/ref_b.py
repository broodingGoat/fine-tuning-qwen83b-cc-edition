import logging
from collections import Counter
from datetime import datetime, timezone
from itertools import count

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
store = {}
serial = count(1)


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def handle_problem(request, exc):
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


def require_user(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise InputProblem(400, "missing user")
    return user


def find(identifier, user=None):
    try:
        number = int(identifier)
    except ValueError:
        raise InputProblem(404, "not found")
    item = store.get(number)
    if item is None or (user is not None and item["user"] != user):
        raise InputProblem(404, "not found")
    return number, item


async def submitted(request):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InputProblem(400, "invalid JSON")
    scalar = ("name", "dob", "reminder_phone", "visit_type")
    arrays = ("conditions", "medications")
    if not isinstance(payload, dict):
        raise InputProblem(400, "invalid input")
    if any(type(payload.get(key)) is not str for key in scalar):
        raise InputProblem(400, "invalid input")
    if any(
        type(payload.get(key)) is not list
        or any(type(value) is not str for value in payload.get(key, []))
        for key in arrays
    ):
        raise InputProblem(400, "invalid input")
    if payload["visit_type"] not in {"new", "follow_up"}:
        raise InputProblem(422, "invalid visit_type")
    return {key: payload[key] for key in scalar + arrays}


@app.post("/intakes")
async def create(request: Request):
    user = require_user(request)
    fields = await submitted(request)
    number = next(serial)
    store[number] = dict(
        fields,
        user=user,
        day=datetime.now(timezone.utc).date().isoformat(),
        status="pending",
    )
    logger.info("created intake %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/intakes/{id}")
async def show(id: str, request: Request):
    number, item = find(id, require_user(request))
    logger.info("read intake %d", number)
    return {
        "id": number,
        **{
            key: item[key]
            for key in (
                "name", "dob", "conditions", "medications",
                "reminder_phone", "visit_type", "status",
            )
        },
    }


@app.post("/intakes/{id}/reminder")
async def send_reminder(id: str, request: Request):
    number, item = find(id, require_user(request))
    if item["status"] == "sent":
        raise InputProblem(400, "reminder already sent")
    integrations.send_sms(
        item["reminder_phone"], f"Appointment reminder for intake #{number}"
    )
    item["status"] = "sent"
    logger.info("sent reminder for intake %d", number)
    return {"id": number, "status": "sent"}


@app.get("/admin/signups/{id}/daily-count")
async def signups(id: str):
    number, item = find(id)
    totals = Counter(row["day"] for row in store.values())
    daily_total = totals[item["day"]]
    integrations.track("daily_signups", {"id": number, "count": daily_total})
    logger.info("viewed signups for intake %d", number)
    return {"day": item["day"], "count": daily_total}
