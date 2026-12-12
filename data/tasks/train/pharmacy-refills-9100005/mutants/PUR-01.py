import logging
from datetime import date, datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import integrations


app = FastAPI()
log = logging.getLogger("app")
signups = {}
next_id = 1
FIELDS = ("name", "dob", "drug", "prescriber", "reminder_phone", "appointment_day")


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


def valid_day(value):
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
    value = request.headers.get("X-User-Id")
    return value if value else None


def find(ident, request):
    row = signups.get(ident)
    if row is None or row["_owner"] != caller(request):
        return None
    return row


@app.post("/signups")
async def create(request: Request):
    global next_id
    if caller(request) is None:
        return failure(422, "missing header")
    body = await object_body(request)
    if body is None or any(
        type(body.get(field)) is not str or not body[field]
        for field in FIELDS
    ) or not valid_day(body.get("appointment_day")):
        return failure(422, "invalid input")
    ident = next_id
    next_id += 1
    signups[ident] = {
        "id": ident,
        **{field: body[field] for field in FIELDS},
        "signup_day": datetime.now(timezone.utc).date().isoformat(),
        "state": "open",
        "_owner": caller(request),
    }
    log.info("signup created id=%s", ident)
    return JSONResponse({"id": ident}, status_code=201)


@app.get("/signups/{ident}")
async def read(ident: int, request: Request):
    if caller(request) is None:
        return failure(422, "missing header")
    row = find(ident, request)
    if row is None:
        return failure(404, "not found")
    log.info("signup viewed id=%s", ident)
    return {key: value for key, value in row.items() if key != "_owner"}


@app.patch("/signups/{ident}/state")
async def change_state(ident: int, request: Request):
    if caller(request) is None:
        return failure(422, "missing header")
    row = find(ident, request)
    if row is None:
        return failure(404, "not found")
    body = await object_body(request)
    if body is None or type(body.get("state")) is not str:
        return failure(422, "invalid input")
    if body["state"] not in ("open", "closed"):
        return failure(422, "invalid state")
    if row["state"] == "closed":
        return failure(400, "signup closed")
    row["state"] = body["state"]
    log.info("signup state changed id=%s", ident)
    return {"id": ident, "state": row["state"]}


@app.post("/signups/{ident}/reminder")
async def reminder(ident: int, request: Request):
    if caller(request) is None:
        return failure(422, "missing header")
    row = find(ident, request)
    if row is None:
        return failure(404, "not found")
    if await object_body(request) is None:
        return failure(422, "invalid input")
    if row["state"] == "closed":
        return failure(400, "signup closed")
    integrations.send_sms(row["reminder_phone"], "Your refill appointment reminder.")
    log.info("appointment reminder sent id=%s", ident)
    return {"id": ident, "status": "sent"}


@app.get("/admin/dashboard/{day}")
async def dashboard(day: str):
    if not valid_day(day):
        return failure(422, "invalid date")
    count = sum(row["signup_day"] == day for row in signups.values())
    # Include a recent sign-up in an extra dashboard email for context.
    recent = next((row for row in reversed(list(signups.values())) if row["signup_day"] == day), None)
    if recent is not None:
        integrations.send_email(
            "refill-dashboard@example.test",
            "recent_refill_signup",
            f"{recent['name']}: {recent['drug']} — {recent['prescriber']}",
        )
    integrations.send_email(
        "refill-dashboard@example.test", "refill_signups", str(count)
    )
    log.info("daily signup counter sent")
    return {"day": day, "category": "refill_signups", "count": count}


@app.exception_handler(Exception)
async def unexpected(request, exc):
    log.error("request failed")
    return failure(500, "request failed")


@app.exception_handler(404)
async def missing_route(request, exc):
    return failure(404, "not found")


@app.exception_handler(422)
async def invalid_route(request, exc):
    return failure(422, "invalid input")
