import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
entries = {}
next_id = 1


class AppError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(AppError)
async def handle_app_error(request, error):
    return JSONResponse(
        status_code=error.status, content={"error": error.message}
    )


def caller(request):
    identity = request.headers.get("X-User-Id")
    if not identity:
        raise AppError(422, "missing user id")
    return identity


async def json_object(request):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise AppError(422, "invalid JSON")
    if not isinstance(payload, dict):
        raise AppError(422, "expected JSON object")
    return payload


def required_string(payload, field):
    if field not in payload or not isinstance(payload[field], str):
        raise AppError(422, "invalid input")
    return payload[field]


def owned(entry_id, identity):
    entry = entries.get(entry_id)
    if entry is None or entry["owner"] != identity:
        raise AppError(404, "entry not found")
    return entry


@app.post("/moods", status_code=201)
async def create_mood(request: Request):
    global next_id
    identity = caller(request)
    payload = await json_object(request)
    mood = required_string(payload, "mood")
    text = required_string(payload, "journal_text")
    phone = required_string(payload, "reminder_phone")
    if mood not in {"calm", "low", "anxious"}:
        raise AppError(422, "invalid mood")
    entry_id = next_id
    next_id += 1
    entries[entry_id] = {
        "owner": identity,
        "mood": mood,
        "journal_text": text,
        "reminder_phone": phone,
        "therapist_note": "",
        "status": "open",
    }
    logger.info("mood created")
    return {"id": entry_id}


@app.get("/moods/{entry_id}")
async def get_mood(entry_id: int, request: Request):
    caller(request)
    entry = entries.get(entry_id)
    if entry is None:
        raise AppError(404, "entry not found")
    logger.info("mood viewed")
    return {
        "id": entry_id,
        "mood": entry["mood"],
        "journal_text": entry["journal_text"],
        "reminder_phone": entry["reminder_phone"],
        "therapist_note": entry["therapist_note"],
        "status": entry["status"],
    }


@app.patch("/moods/{entry_id}/therapist-note")
async def change_note(entry_id: int, request: Request):
    entry = owned(entry_id, caller(request))
    payload = await json_object(request)
    note = required_string(payload, "therapist_note")
    if entry["status"] == "closed":
        raise AppError(400, "entry is closed")
    entry["therapist_note"] = note
    logger.info("therapist note updated")
    return {"id": entry_id, "therapist_note": note}


@app.post("/moods/{entry_id}/reminder")
async def remind(entry_id: int, request: Request):
    entry = owned(entry_id, caller(request))
    await json_object(request)
    integrations.send_sms(
        entry["reminder_phone"], "Time for your journal check-in."
    )
    integrations.track("journal_reminder_sent", {"kind": "mood"})
    logger.info("journal reminder sent")
    return {"id": entry_id, "sent": True}


@app.post("/moods/{entry_id}/close")
async def close_mood(entry_id: int, request: Request):
    entry = owned(entry_id, caller(request))
    await json_object(request)
    if entry["status"] == "closed":
        raise AppError(400, "entry is closed")
    entry["status"] = "closed"
    logger.info("mood closed")
    return {"id": entry_id, "status": "closed"}
