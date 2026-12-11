import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
events = logging.getLogger("app")
sequence = itertools.count(1)
moods = {}


class Rejected(Exception):
    def __init__(self, code, reason):
        self.code, self.reason = code, reason


@app.exception_handler(Rejected)
async def rejected_response(request: Request, exc: Rejected):
    return JSONResponse({"error": exc.reason}, status_code=exc.code)


def identity_of(request: Request):
    value = request.headers.get("x-user-id", "")
    if not value:
        raise Rejected(422, "missing user id")
    return value


def lookup(number: int, request: Request):
    identity = identity_of(request)
    item = moods.get(number)
    if item is None or item["user"] != identity:
        raise Rejected(404, "entry not found")
    return item


async def fields(request: Request, *names):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Rejected(422, "invalid JSON")
    if type(value) is not dict:
        raise Rejected(422, "expected JSON object")
    for name in names:
        if type(value.get(name)) is not str:
            raise Rejected(422, "invalid input")
    return value


@app.post("/moods", status_code=201)
async def add(request: Request):
    identity = identity_of(request)
    supplied = await fields(request, "mood", "journal_text", "reminder_phone")
    if supplied["mood"] not in ("calm", "low", "anxious"):
        raise Rejected(422, "invalid mood")
    number = next(sequence)
    moods[number] = {
        "user": identity,
        "mood": supplied["mood"],
        "journal_text": supplied["journal_text"],
        "reminder_phone": supplied["reminder_phone"],
        "therapist_note": "",
        "status": "open",
    }
    events.info("created mood")
    return {"id": number}


@app.get("/moods/{id}")
async def show(id: int, request: Request):
    item = lookup(id, request)
    events.info("read mood")
    return dict(
        id=id,
        mood=item["mood"],
        journal_text=item["journal_text"],
        reminder_phone=item["reminder_phone"],
        therapist_note=item["therapist_note"],
        status=item["status"],
    )


@app.patch("/moods/{id}/therapist-note")
async def annotate(id: int, request: Request):
    item = lookup(id, request)
    supplied = await fields(request, "therapist_note")
    if item["status"] != "open":
        raise Rejected(400, "entry is closed")
    item["therapist_note"] = supplied["therapist_note"]
    events.info("updated therapist note")
    return {"id": id, "therapist_note": item["therapist_note"]}


@app.post("/moods/{id}/reminder")
async def send_reminder(id: int, request: Request):
    item = lookup(id, request)
    await fields(request)
    integrations.send_sms(item["reminder_phone"], "Time for your journal check-in.")
    integrations.track("journal_reminder_sent", {"kind": "mood"})
    events.info("sent journal reminder")
    return {"id": id, "sent": True}


@app.post("/moods/{id}/close")
async def finish(id: int, request: Request):
    item = lookup(id, request)
    await fields(request)
    if item["status"] != "open":
        raise Rejected(400, "entry is closed")
    item["status"] = "closed"
    events.info("closed mood")
    return {"id": id, "status": "closed"}
