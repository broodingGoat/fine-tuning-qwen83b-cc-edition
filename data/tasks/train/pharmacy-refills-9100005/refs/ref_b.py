import logging
from datetime import date, datetime, timezone
from itertools import count

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import integrations


app = FastAPI()
events = logging.getLogger("app")
records = {}
sequence = count(1)
INPUTS = {"name", "dob", "drug", "prescriber", "reminder_phone", "appointment_day"}


def reject(code, text):
    return JSONResponse(status_code=code, content={"error": text})


def calendar_day(text):
    try:
        return type(text) is str and date.fromisoformat(text).isoformat() == text
    except ValueError:
        return False


async def incoming(request):
    try:
        value = await request.json()
        return value if type(value) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def user(request):
    return request.headers.get("X-User-Id") or None


def owned(ident, request):
    item = records.get(ident)
    return item if item is not None and item["owner"] == user(request) else None


@app.post("/signups")
async def add(request: Request):
    identity = user(request)
    if identity is None:
        return reject(422, "missing header")
    data = await incoming(request)
    if data is None or any(
        type(data.get(key)) is not str or len(data[key]) == 0 for key in INPUTS
    ):
        return reject(422, "invalid input")
    if not calendar_day(data["appointment_day"]):
        return reject(422, "invalid date")

    number = next(sequence)
    records[number] = {
        "owner": identity,
        "details": {key: data[key] for key in INPUTS},
        "day": datetime.now(timezone.utc).date().isoformat(),
        "state": "open",
    }
    events.info("created signup %d", number)
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/signups/{ident}")
async def show(ident: int, request: Request):
    if user(request) is None:
        return reject(422, "missing header")
    entry = owned(ident, request)
    if entry is None:
        return reject(404, "not found")
    events.info("read signup %d", ident)
    return {
        "id": ident,
        **entry["details"],
        "signup_day": entry["day"],
        "state": entry["state"],
    }


@app.patch("/signups/{ident}/state")
async def set_state(ident: int, request: Request):
    if user(request) is None:
        return reject(422, "missing header")
    entry = owned(ident, request)
    if entry is None:
        return reject(404, "not found")
    data = await incoming(request)
    if data is None or type(data.get("state")) is not str:
        return reject(422, "invalid input")
    requested = data["state"]
    if requested not in {"open", "closed"}:
        return reject(422, "invalid state")
    if entry["state"] == "closed":
        return reject(400, "signup closed")
    entry["state"] = requested
    events.info("updated signup %d", ident)
    return {"id": ident, "state": requested}


@app.post("/signups/{ident}/reminder")
async def send_reminder(ident: int, request: Request):
    if user(request) is None:
        return reject(422, "missing header")
    entry = owned(ident, request)
    if entry is None:
        return reject(404, "not found")
    if await incoming(request) is None:
        return reject(422, "invalid input")
    if entry["state"] == "closed":
        return reject(400, "signup closed")
    integrations.send_sms(
        phone=entry["details"]["reminder_phone"],
        text="Your refill appointment reminder.",
    )
    events.info("sent reminder for signup %d", ident)
    return {"id": ident, "status": "sent"}


@app.get("/admin/dashboard/{day}")
async def daily_count(day: str):
    if not calendar_day(day):
        return reject(422, "invalid date")
    total = len([entry for entry in records.values() if entry["day"] == day])
    integrations.send_email(
        to="refill-dashboard@example.test",
        subject="refill_signups",
        body=str(total),
    )
    events.info("sent signup dashboard counter")
    return {"day": day, "category": "refill_signups", "count": total}


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return reject(422, "invalid input")


@app.exception_handler(404)
async def route_not_found(request, exc):
    return reject(404, "not found")


@app.exception_handler(Exception)
async def server_error(request, exc):
    events.error("request failed")
    return reject(500, "request failed")
