import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


@dataclass
class Profile:
    owner: str
    name: str
    class_year: int
    employer: str
    reunion_contact_phone: str
    visibility: str
    reminder_sent: bool = False


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


app = FastAPI()
app.state.records = {}
app.state.next_id = 1
events = logging.getLogger("app")


@app.exception_handler(Problem)
async def handle_problem(request, exc):
    return JSONResponse(
        status_code=exc.status, content={"error": exc.message}
    )


def identity(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise Problem(400, "missing caller")
    return value


def find(profile_id, request):
    owner = identity(request)
    profile = app.state.records.get(profile_id)
    if profile is None or profile.owner != owner:
        raise Problem(404, "profile not found")
    return profile


async def input_fields(request, schema):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Problem(400, "invalid input")
    if not isinstance(payload, dict):
        raise Problem(400, "invalid input")
    if any(type(payload.get(field)) is not kind for field, kind in schema):
        raise Problem(400, "invalid input")
    return payload


def check_visibility(value):
    if value not in {"listed", "unlisted"}:
        raise Problem(422, "invalid visibility")


@app.post("/profiles")
async def create(request: Request):
    owner = identity(request)
    payload = await input_fields(request, (
        ("name", str), ("class_year", int), ("employer", str),
        ("reunion_contact_phone", str), ("visibility", str),
    ))
    check_visibility(payload["visibility"])
    number = app.state.next_id
    app.state.next_id += 1
    app.state.records[number] = Profile(
        owner=owner,
        name=payload["name"],
        class_year=payload["class_year"],
        employer=payload["employer"],
        reunion_contact_phone=payload["reunion_contact_phone"],
        visibility=payload["visibility"],
    )
    events.info("created profile %d", number)
    return {"id": number}


@app.get("/profiles/{profile_id}")
async def view(profile_id: int, request: Request):
    item = find(profile_id, request)
    events.info("viewed profile %d", profile_id)
    return dict(
        id=profile_id, name=item.name, class_year=item.class_year,
        employer=item.employer, visibility=item.visibility,
    )


@app.put("/profiles/{profile_id}")
async def revise(profile_id: int, request: Request):
    item = find(profile_id, request)
    payload = await input_fields(
        request, (("employer", str), ("visibility", str))
    )
    check_visibility(payload["visibility"])
    item.employer = payload["employer"]
    item.visibility = payload["visibility"]
    events.info("updated profile %d", profile_id)
    return {
        "id": profile_id, "employer": item.employer,
        "visibility": item.visibility,
    }


@app.post("/profiles/{profile_id}/reminder")
async def remind(profile_id: int, request: Request):
    item = find(profile_id, request)
    if item.reminder_sent:
        raise Problem(409, "reminder already sent")
    integrations.send_sms(
        item.reunion_contact_phone, "Your reunion reminder is ready."
    )
    integrations.track(
        "reunion_reminder_sent", {"profile_id": profile_id}
    )
    item.reminder_sent = True
    events.info("sent reunion reminder for profile %d", profile_id)
    return {"sent": True}
